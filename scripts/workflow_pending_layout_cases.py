"""Stage 2A cases in the supported private schema venue; no daemon/provider."""
from __future__ import annotations

from contextlib import closing, contextmanager
from tempfile import TemporaryDirectory
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
import traceback
from typing import Any, Iterator
from unittest.mock import patch

from runtime.infrastructure.database import Database
from runtime.infrastructure.workflow_schema import (
    _execute_ddl, _read_structure, initialize_complete_org_schema, validate_workflow_schema,
)
from runtime.infrastructure.workflow_sequential_schema import SEQUENTIAL_PENDING_OBJECTS, sequential_ddl
from runtime.infrastructure.workflow_task_ownership import initialize_fresh_sequential_ownership
from runtime.workflows.sequential_history import _ReadBudget, read_sequential_history, read_sequential_layout
from runtime.workflows.sequential_run_validation import _selected_layout


def _classic_fixture(path: Path, *, expected_org_slug: str) -> Database:
    """Frozen old canonical layout as a test input, never an upgrade installer."""
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    os.close(fd)
    db = Database(path)
    initialize_complete_org_schema(db, expected_org_slug=expected_org_slug, layout='J')
    with db.workflow_schema_transaction() as conn:
        _execute_ddl(conn, sequential_ddl(2))
        conn.execute('INSERT INTO workflow_seq_schema_versions VALUES (2)')
        initialize_fresh_sequential_ownership(conn)
    db._task_ownership_org = expected_org_slug
    return db


@contextmanager
def _fixture(ns: dict[str, Any], *, pending: bool = True) -> Iterator[Any]:
    # Test-side input construction, preserving existing fixture definitions.
    with patch.dict(ns, {} if pending else {'initialize_fresh_org_database': _classic_fixture}):
        with ns['s5fixture'](recoveries=2) as f:
            assert read_sequential_layout(f.conn).pending is pending
            yield f


def _keys(conn: sqlite3.Connection, table: str) -> set[tuple[str, str]]:
    return {tuple(row) for row in conn.execute('SELECT initiator_task_id,notification_id FROM ' + table)}


def _equal(conn: sqlite3.Connection) -> None:
    actual = _keys(conn, 'workflow_seq_pending')
    expected = _keys(conn, 'workflow_seq_inbox') - _keys(conn, 'workflow_seq_consumed_notifications')
    assert actual == expected, (actual - expected, expected - actual)
    assert conn.execute('PRAGMA foreign_key_check').fetchone() is None


def _readers(f: Any) -> dict:
    from runtime.infrastructure.workflow_schema_load import read_org_layout
    from runtime.identities.admission import validate_naming_install_admission
    from runtime.daemon.workflow_setup_status import _current_layout
    from runtime.workflows.cutover import WorkflowCutoverStore
    from runtime.workflows.sequential_builtin import SequentialBuiltinStore
    from runtime.workflows.sequential_settlement import _page
    from runtime.infrastructure.memory_collection import loaded_identity, IdentityUnavailable
    before, changes = tuple(f.conn.iterdump()), f.conn.total_changes
    layout = read_sequential_layout(f.conn)
    assert layout.schema_version == 2 and layout.ownership == 2
    assert read_sequential_history(f.conn, expected_org_slug='scratch').layout == layout
    assert _read_structure(f.conn) == ('J', True)
    assert 'workflow_seq_runs' in _selected_layout(f.conn, _ReadBudget())
    validate_workflow_schema(f.conn, expected_org_slug='scratch')
    read_org_layout(f.conn, expected_org_slug='scratch', legacy=lambda: (_ for _ in ()).throw(AssertionError('legacy fallback')))
    assert _current_layout(f.root.parent.parent, 'scratch', time.monotonic() + 5) == dict(
        state='installed_verified', reason='registered')
    cutover = WorkflowCutoverStore(f.db, org_slug='scratch')
    assert cutover.get()['org_slug'] == 'scratch'
    downgrade = cutover.downgrade_preflight()
    SequentialBuiltinStore(f.org).ensure_registered()
    _page(f.org, '')
    try:
        identity = loaded_identity(f.org)
    except IdentityUnavailable as exc:
        # Existing main has no org_state.validate_workflow_schema alias. This
        # is an unchanged identity refusal, not a layout read or an identity
        # PASS. The compatibility case compares the observed result verbatim.
        memory = str(exc)
        assert memory == 'identity_workflow_validator_alias', memory
    else:
        covered = {(row['module'], row['qualname']) for row in identity['loaded_code']}
        assert ('runtime.workflows.sequential_history', '_read_layout') in covered
        memory = 'loaded identity verified'
    f.conn.execute('BEGIN')
    try:
        validate_naming_install_admission(f.conn, org_slug='scratch', expected_db_path=str(f.db.db_path))
        blockers = cutover._compatibility_blockers(f.conn)
        assert all(row.get('record_id') != 'workflow_seq_pending' for row in
                   blockers + downgrade['blockers']), 'derived pending keys added a cutover blocker'
    finally:
        f.conn.rollback()
    assert tuple(f.conn.iterdump()) == before and f.conn.total_changes == changes
    print('PASS PR2 reader boundaries', 'pending' if layout.pending else 'classic',
          'load complete selected retained naming setup-status cutover builtin settlement; zero writes;',
          'memory identity observation:', memory, flush=True)
    # Compare blocker/eligibility answers, not each fixture's creation time in
    # the nested cutover event projection.
    return dict(memory=memory, compatibility=blockers,
                downgrade=dict(eligible=downgrade['eligible'], blockers=downgrade['blockers']))


def _retained(ns: dict[str, Any], f: Any) -> None:
    from runtime.infrastructure.workflow_coding_schema import _read_retained_coding
    from runtime.infrastructure.workflow_schema import _sequential_legacy_read
    # Exercise the independent retained entry without an enrolled sequential
    # inventory, and the older cancellation scope's base-table-only inventory.
    with f.db.workflow_schema_transaction() as conn:
        for inventory in (None, {'workflow_seq_schema_versions': [{'version': 2}]}):
            token = _sequential_legacy_read.set(None if inventory is None else (conn, inventory))
            try:
                # The registered native task/results need their complete owner
                # for retained recognition; an empty fixture avoids that seam.
                if conn.execute('SELECT 1 FROM workflow_seq_pending LIMIT 1').fetchone():
                    key = conn.execute('SELECT initiator_task_id,notification_id FROM workflow_seq_pending LIMIT 1').fetchone()
                    conn.execute('SAVEPOINT missing_pending')
                    conn.execute('DELETE FROM workflow_seq_pending WHERE initiator_task_id=? AND notification_id=?', tuple(key))
                    try:
                        _read_retained_coding(conn, expected_org_slug='scratch')
                    except ValueError as exc:
                        assert str(exc) == 'workflow_seq_initiator_pending_conflict', str(exc)
                    else:
                        raise AssertionError('retained reader skipped missing pending key')
                    finally:
                        conn.execute('ROLLBACK TO missing_pending')
                        conn.execute('RELEASE missing_pending')
            finally:
                _sequential_legacy_read.reset(token)
    print('PASS PR2 retained pending check without complete enrollment', flush=True)


def _retained_refusal(ns: dict[str, Any], f: Any) -> str:
    before = ns['storage_snapshot'](f.conn)
    f.conn.execute('SAVEPOINT retained_operational')
    try:
        f.conn.execute('INSERT INTO workflow_coding_mappings VALUES (?,?,?,?,?,?,?,?,?,?)',
            ('retained-mapping', 'scratch', 'release/happyranch/coding', 1, 'founder',
             'retained-op', 'a' * 64, b'{}', 'b' * 64, '2026-12-03T00:00:00+00:00'))
        assert read_sequential_layout(f.conn).sequential
        try:
            read_sequential_history(f.conn, expected_org_slug='scratch')
        except ValueError as exc:
            code = str(exc)
            assert code == 'workflow_coding_data_unsupported: workflow_coding_mappings', code
        else:
            raise AssertionError('retained operational data became attachable')
    finally:
        f.conn.execute('ROLLBACK TO retained_operational')
        f.conn.execute('RELEASE retained_operational')
    assert ns['storage_snapshot'](f.conn) == before
    return code


def _triggers(ns: dict[str, Any], f: Any) -> None:
    statements: list[str] = []
    with f.db.observe_trace(statements.append):
        _equal(f.conn)
        ns['s5release'](f)
        for index in (0, 1):
            ns['s5finish'](f, index)
            _equal(f.conn)
        ns['s5newsession'](f, 'pending-redelivery-1')
        first = ns['s5page'](f, 'pending-redelivery-1', write=True)
        _equal(f.conn)
        ns['s5newsession'](f, 'pending-redelivery-2')
        page = ns['s5page'](f, 'pending-redelivery-2', write=True)
        assert first == page and len(page['notifications']) == 2
        keys = sorted(item['notification_id'] for item in page['notifications'])
        _, receipt = ns['s5consume'](f, 'pending-redelivery-2',
            dict(action='workflow_wait', consume_notifications=keys[:1]), lambda: dict(wait=True))
        assert json.loads(receipt)['consume_notifications'] == keys[:1]
        _equal(f.conn)
        assert _keys(f.conn, 'workflow_seq_pending') == {(f.source.id, keys[1])}
        ns['s5newsession'](f, 'pending-redelivery-3')
        page = ns['s5page'](f, 'pending-redelivery-3', write=True)
        assert [item['notification_id'] for item in page['notifications']] == keys[1:]
        ns['s5consume'](f, 'pending-redelivery-3', dict(action='workflow_wait'), lambda: dict(wait=True))
        _equal(f.conn)
        assert not _keys(f.conn, 'workflow_seq_pending')
    for table in ('workflow_seq_inbox', 'workflow_seq_consumed_notifications'):
        inserts = [sql.lstrip().upper() for sql in statements if sql.lstrip().upper().startswith('INSERT')
                   and ('INTO ' + table.upper() + ' ') in sql.upper()]
        assert inserts and all(sql.startswith('INSERT INTO ') and ' ON CONFLICT ' not in sql for sql in inserts), table


def _rollback(ns: dict[str, Any], f: Any) -> None:
    from runtime.workflows.sequential_initiator import hold_and_wake_uncommitted
    ns['s5release'](f)
    ns['s4closed'](f, f.ids.visit_id)
    before = ns['storage_snapshot'](f.conn)
    run = ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)
    capture = f.org.workflow_authority.capture_admission()
    try:
        with f.org.workflow_authority.admission_writer(capture) as writer:
            hold_and_wake_uncommitted(writer, f.db, org_slug='scratch', run_id=run['id'],
                visit_id=f.ids.visit_id, expected_cas=run['cas'], compiled=f.compiled,
                authority=f.org.workflow_authority, capture=capture)
            _equal(f.conn)
            assert _keys(f.conn, 'workflow_seq_pending')
            raise RuntimeError('private interruption before hold commit')
    except RuntimeError as exc:
        assert str(exc) == 'private interruption before hold commit'
    assert ns['storage_snapshot'](f.conn) == before
    _equal(f.conn)
    before = ns['storage_snapshot'](f.conn)
    try:
        f.conn.execute('INSERT INTO workflow_seq_pending VALUES (?,?)', ('missing-source', 'missing-notification'))
    except sqlite3.IntegrityError as exc:
        assert str(exc) == 'FOREIGN KEY constraint failed'
    else:
        raise AssertionError('pending accepted an orphan inbox key')
    finally:
        f.conn.rollback()
    assert ns['storage_snapshot'](f.conn) == before
    # The earlier failed hold was rolled back; finish the untouched sibling
    # so consumption reaches its own injected pre-COMMIT interruption.
    ns['s5finish'](f, 1)
    ns['s5newsession'](f, 'pending-rollback')
    ns['s5page'](f, 'pending-rollback', write=True)
    before = ns['storage_snapshot'](f.conn)
    try:
        ns['s5consume'](f, 'pending-rollback', dict(action='workflow_wait'), lambda: dict(wait=True), crash=True)
    except RuntimeError as exc:
        assert 'deterministic crash' in str(exc)
    else:
        raise AssertionError('consumption interruption was lost')
    assert ns['storage_snapshot'](f.conn) == before
    _equal(f.conn)
    # An actual empty receipt supplies all FK parents for an adversarial raw
    # trigger check. It does not claim this corrupt prefix is a writer history.
    ns['s5consume'](f, 'pending-rollback', dict(action='workflow_wait', consume_notifications=[]), lambda: dict(wait=True))
    receipt = f.conn.execute('SELECT id FROM workflow_seq_consumption_receipts').fetchone()[0]
    task, notification = next(iter(_keys(f.conn, 'workflow_seq_pending')))
    f.conn.execute('DELETE FROM workflow_seq_pending WHERE initiator_task_id=? AND notification_id=?', (task, notification))
    f.conn.commit()
    before = ns['storage_snapshot'](f.conn)
    try:
        f.conn.execute('INSERT INTO workflow_seq_consumed_notifications VALUES (?,?,?,?)',
                       (task, notification, 'pending-rollback', receipt))
    except sqlite3.IntegrityError as exc:
        assert str(exc) == 'sequential pending key missing'
    else:
        raise AssertionError('consumption hid a missing pending key')
    finally:
        f.conn.rollback()
    assert ns['storage_snapshot'](f.conn) == before
    f.conn.execute('INSERT INTO workflow_seq_pending VALUES (?,?)', (task, notification))
    f.conn.commit()
    _equal(f.conn)


def _corruption(ns: dict[str, Any], f: Any) -> None:
    definitions = {row[0]: (row[1], row[2]) for row in f.conn.execute(
        'SELECT name,type,sql FROM sqlite_schema') if row[0] in SEQUENTIAL_PENDING_OBJECTS}
    assert definitions.keys() == SEQUENTIAL_PENDING_OBJECTS
    cases = [(name, ['DROP ' + definitions[name][0] + ' ' + name]) for name in sorted(definitions)]
    cases += [('extra', ['CREATE INDEX workflow_seq_extra ON workflow_seq_runs(cas)']),
        ('extra_alias', ['CREATE INDEX private_extra ON workflow_seq_inbox(run_id)']),
        ('altered_table', ['DROP TABLE workflow_seq_pending',
                           'CREATE TABLE workflow_seq_pending (initiator_task_id TEXT NOT NULL,notification_id TEXT NOT NULL,PRIMARY KEY(initiator_task_id,notification_id)) WITHOUT ROWID']),
        ('rowid_table', ['DROP TABLE workflow_seq_pending', definitions['workflow_seq_pending'][1].replace(' WITHOUT ROWID', '')]),
        ('altered_index', ['DROP INDEX workflow_seq_inbox_run',
                           'CREATE INDEX workflow_seq_inbox_run ON workflow_seq_inbox(event_id)']),
        ('altered_trigger', ['DROP TRIGGER workflow_seq_pending_consumption_insert',
                            'CREATE TRIGGER workflow_seq_pending_consumption_insert AFTER INSERT ON workflow_seq_consumed_notifications BEGIN SELECT 1; END'])]
    for name, statements in cases:
        before = ns['storage_snapshot'](f.conn)
        f.conn.execute('SAVEPOINT private_damage')
        try:
            for sql in statements:
                f.conn.execute(sql)
            for label, call in (('complete', lambda: read_sequential_layout(f.conn)),
                                ('retained', lambda: _read_structure(f.conn)),
                                ('selected', lambda: _selected_layout(f.conn, _ReadBudget()))):
                try:
                    call()
                except ValueError as exc:
                    assert str(exc) in ('workflow_seq_complete_layout_mismatch', 'workflow_schema_object_set_mismatch',
                                        'workflow_schema_layout_mismatch', 'workflow_seq_selected_layout_mismatch'), (name, label, str(exc))
                else:
                    raise AssertionError((name, label, 'accepted noncanonical shape'))
        finally:
            f.conn.execute('ROLLBACK TO private_damage')
            f.conn.execute('RELEASE private_damage')
        assert ns['storage_snapshot'](f.conn) == before
        print('PASS PR2 exact refusal', name, flush=True)
    ns['s5release'](f)
    ns['s5finish'](f, 0)
    ns['s5finish'](f, 1)
    ns['s5newsession'](f, 'pending-equality')
    page = ns['s5page'](f, 'pending-equality', write=True)
    keys = sorted(item['notification_id'] for item in page['notifications'])
    ns['s5consume'](f, 'pending-equality', dict(action='workflow_wait', consume_notifications=keys[:1]), lambda: dict(wait=True))
    for name in ('missing', 'extra_consumed', 'same_count_wrong_keys'):
        before = ns['storage_snapshot'](f.conn)
        f.conn.execute('SAVEPOINT wrong_pending')
        try:
            if name != 'extra_consumed':
                f.conn.execute('DELETE FROM workflow_seq_pending WHERE notification_id=?', (keys[1],))
            if name != 'missing':
                f.conn.execute('INSERT INTO workflow_seq_pending VALUES (?,?)', (f.source.id, keys[0]))
            if name == 'same_count_wrong_keys':
                assert f.conn.execute('SELECT count(*) FROM workflow_seq_pending').fetchone()[0] == 1
            try:
                read_sequential_history(f.conn, expected_org_slug='scratch')
            except ValueError as exc:
                assert str(exc) == 'workflow_seq_initiator_pending_conflict', (name, str(exc))
            else:
                raise AssertionError((name, 'accepted incorrect pending keys'))
        finally:
            f.conn.execute('ROLLBACK TO wrong_pending')
            f.conn.execute('RELEASE wrong_pending')
        assert ns['storage_snapshot'](f.conn) == before
        print('PASS PR2 key equality refusal', name, flush=True)
    _retained(ns, f)


_SELECTED = 'idx_task_thread_links_selected'


def _link_programs(conn: sqlite3.Connection, writer: str, *, run: str | None = None) -> list:
    roots = {r[0]: r[1] for r in conn.execute('SELECT rootpage,name FROM sqlite_schema WHERE rootpage>0')}
    fks = [tuple(r) for r in conn.execute('PRAGMA foreign_key_list(task_thread_links)')]
    indexes = [tuple(r) for r in conn.execute('PRAGMA index_list(task_thread_links)')]
    columns = {r[1]: [tuple(c) for c in conn.execute(f'PRAGMA index_xinfo("{r[1]}")')] for r in indexes}
    print('PR2_LINK_LAYOUT', json.dumps(dict(roots=roots, fks=fks, indexes=indexes, columns=columns,
          table=[tuple(r) for r in conn.execute('PRAGMA table_xinfo(task_thread_links)')])), flush=True)
    assert {r[3] for r in fks if r[2] == 'tasks' and r[4] == 'id'} == {'root_task_id', 'selected_task_id'}
    assert not conn.in_transaction and conn.execute('PRAGMA foreign_keys').fetchone()[0] == 1
    original = conn.execute('PRAGMA defer_foreign_keys').fetchone()[0]
    statements = {
        'probe': ('INSERT INTO tasks(id,status,assigned_agent,team,brief,created_at,updated_at) '
                  'VALUES (?,?,?,?,?,?,?)', ('plan-task', 'pending', 's3_author', 'engineering',
                  'Plan only', '2026-12-07T00:00:00+00:00', '2026-12-07T00:00:00+00:00')),
        'writer': (writer, ()),
    }
    if run:
        statements['event'] = (("INSERT INTO workflow_seq_events "
            "(id,run_id,engine_version,sequence,operation_key,kind,prior_digest,event_bytes,event_digest) "
            "VALUES (?,?,2,1,?,'admitted',?,?,?)"), ('plan-event', run, 'plan-operation', '0'*64, b'{}', '0'*64))
    checks = []
    conn.execute('BEGIN')
    try:
        for deferred in (0, 1):
            for label, (sql, args) in statements.items():
                conn.execute(f'PRAGMA defer_foreign_keys={deferred}')
                assert conn.execute('PRAGMA defer_foreign_keys').fetchone()[0] == deferred
                program = [tuple(r) for r in conn.execute(f'EXPLAIN /* {label} {deferred} */ ' + sql, args)]
                cursors, opened, scans, links = {}, set(), [], []
                for start, row in enumerate(program):
                    pc, op, cursor, page, database, *_ = row
                    if pc == 0:
                        cursors.clear()
                    if op in ('OpenRead', 'OpenWrite', 'ReopenIdx') and database == 0:
                        name = roots[page]
                        cursors[cursor] = name
                        opened.add(name)
                        if name in ('task_thread_links', _SELECTED):
                            links.append((name, program[start:start+9]))
                    elif op in ('Close', 'OpenEphemeral', 'OpenPseudo', 'SorterOpen'):
                        cursors.pop(cursor, None)
                    elif op in ('Rewind', 'Last') and cursor in cursors:
                        scans.append((cursors[cursor], row))
                print('PR2_' + ('EVENT' if label == 'event' else 'TASK') + '_INSERT_PLAN ' +
                      json.dumps(dict(label=label, deferred_foreign_keys=deferred, history_scans=scans,
                                      program=program)), flush=True)
                print('LINK_PROBES', label, deferred, links, flush=True)
                checks.append((label, deferred, scans, opened, links, program))
    finally:
        conn.rollback()
        conn.execute(f'PRAGMA defer_foreign_keys={original}')
    return checks


def _check_programs(checks: list, *, run: bool) -> None:
    for label, deferred, scans, opened, links, program in checks:
        if label == 'event':
            assert not [r for name, r in scans if name == 'workflow_seq_runs'], scans
            assert 'workflow_seq_runs_last_event' in opened
            if deferred:
                assert 'workflow_seq_visits_predecessor' in opened
        elif deferred and run:
            required = {'workflow_seq_controls_actor_task', 'workflow_seq_outbox_task',
                        'workflow_seq_evidence_task', 'workflow_seq_outputs_task',
                        'workflow_seq_receipts_initiator'}
            assert required <= opened, ('task INSERT missing deferred-FK indexes', required - opened)
        assert not scans, (label, 'INSERT scans persistent history for deferred FK', deferred, scans)
        if deferred and label != 'event':
            key, = [r[3] for r in program if (r[1] == 'Variable' and r[2] == 1)
                    or (r[1] == 'String8' and r[5] == 'TASK-108')]
            bounded = set()
            for name, block in links:
                cursor = block[0][2]
                if block[2][1:3] != ('SeekGE', cursor):
                    continue  # The table also opens for the secondary index's PK lookup.
                seek, bound = block[2:4]
                assert bound[1:3] == ('IdxGT', cursor) and seek[3] == bound[3]
                assert seek[4:6] == bound[4:6] == (key, '1')
                assert any(r[1] == 'FkCounter' and r[3] == -1 for r in block if r[0] < bound[3])
                bounded.add(name)
            assert bounded == {_SELECTED, 'task_thread_links'}, (label, links)


def _link_cases(ns: dict[str, Any], f: Any, path: Path) -> None:
    from runtime.daemon.task_discussions import DiscussionCommit, NewDiscussionThread, _card, _insert as link, _receipt
    from runtime.infrastructure.thread_mentions import MessageAddresses
    from runtime.models import TaskRecord

    def task(number: int, parent: str | None = None) -> TaskRecord:
        return TaskRecord(id=f'TASK-{number}', assigned_agent='reader', brief='Review',
                          status='in_progress', parent_task_id=parent)

    def snapshot() -> tuple:
        with closing(sqlite3.connect(path)) as raw:
            assert not raw.execute('PRAGMA foreign_key_check').fetchall()
            return ns['storage_snapshot'](raw)

    from runtime.infrastructure.db.task_discussions import Discussion, resolve_task_discussions, settle_task_discussion
    from runtime.orchestrator.authority import _live_schema_digest, _release_schema_digest, _RELEASE_REFERENCE_HISTORIES
    from runtime.infrastructure.thread_file_operations import install_thread_file_schema
    from runtime.infrastructure.thread_message_operations import install_send_schema

    def index(db: Database) -> int:
        ddl = f'CREATE INDEX {_SELECTED} ON task_thread_links(selected_task_id)'
        sql, page = db.execute('SELECT sql,rootpage FROM sqlite_schema WHERE name=?', (_SELECTED,)).fetchone()
        assert sql == ddl
        assert [tuple(r)[2:] for r in db.execute('PRAGMA index_list(task_thread_links)') if r[1] == _SELECTED] == [(0, 'c', 0)]
        assert [tuple(r)[2:] for r in db.execute(f'PRAGMA index_xinfo({_SELECTED})') if r[5]] == [
            ('selected_task_id', 0, 'BINARY', 1)]
        return page

    with closing(Database(path)) as db:
        index(db)
        assert not db.execute("SELECT name FROM sqlite_schema WHERE name GLOB 'workflow_*'").fetchall()
        db.insert_task(task(100))
        assert db.execute('PRAGMA foreign_keys').fetchone()[0] == 1
        for i, (mode, missing) in enumerate(((0, 'child'), (1, 'child'), (1, 'root'),
                                             (1, 'cure'), (0, ''), (1, ''))):
            root = task(101 + i*2)
            child = task(102 + i*2, root.id)
            if missing != 'root':
                db.insert_task(root)
            if not missing:
                db.insert_task(child)
            body = DiscussionCommit(question=f'Question {i}', request_key=f'1700000000.{i:016}',
                preview_digest='a'*64, new=NewDiscussionThread(subject='Review', agent_ids=['reader']))
            preview = dict(destination=dict(thread_id=None, subject='Review'),
                audience=dict(founder=True, agents=['reader'], guests=[], archived=False),
                root=_card('scratch', root), selected=_card('scratch', child), outcome=dict(kind='delayed'))
            before = snapshot()
            stage = 'statement'
            try:
                with db.shared_artifact_transaction() as conn:
                    conn.execute(f'PRAGMA defer_foreign_keys={mode}')
                    assert conn.in_transaction and conn.execute('PRAGMA defer_foreign_keys').fetchone()[0] == mode
                    receipt, _ = link(db, conn, child.id, body, 'b'*64, preview, MessageAddresses(()))
                    if missing in ('child', 'cure'):
                        fk, = [r[0] for r in conn.execute('PRAGMA foreign_key_list(task_thread_links)').fetchall()
                               if r[3] == 'selected_task_id']
                        assert [tuple(r) for r in conn.execute('PRAGMA foreign_key_check(task_thread_links)')] == [
                            ('task_thread_links', None, 'tasks', fk)]
                    if missing == 'cure':
                        trace = []
                        with db.observe_trace(trace.append) as observed:
                            db._insert_task_uncommitted(child)
                        assert not observed.failed and not conn.execute('PRAGMA foreign_key_check').fetchall()
                        writer, = {s for s in trace if s.startswith('INSERT INTO tasks (')}
                        assert len(writer.split(')')[0].split(',')) == 23
                    stage = 'commit'
            except sqlite3.IntegrityError as exc:
                if missing == 'root':
                    assert stage == 'statement' and str(exc) == 'task_thread_invalid_root'
                else:
                    assert missing == 'child' and exc.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_FOREIGNKEY
                    assert stage == ('commit' if mode else 'statement')
                assert not db.in_transaction and snapshot() == before
                print('PR2_LINK_ROLLBACK', missing, mode, stage, exc, flush=True)
                if missing == 'root':
                    continue
                db.insert_task(child)
                with db.shared_artifact_transaction() as conn:
                    receipt, _ = link(db, conn, child.id, body, 'b'*64, preview, MessageAddresses(()))
                missing = 'retry'
            assert missing in ('', 'cure', 'retry') and not db.in_transaction
            assert _receipt(db, child.id, body.request_key, 'b'*64) == receipt
            thread = receipt['thread_id']
            rows = db.execute('SELECT task_id,agent,action,payload FROM audit_log '
                              'WHERE task_id IN (?,?) ORDER BY id', (thread, root.id)).fetchall()
            assert [tuple(r)[:3] for r in rows] == [(thread, 'founder', 'thread_started'),
                (thread, 'reader', 'thread_reply_wake_created'),
                (thread, 'founder', 'thread_message_sent'), (root.id, 'founder', 'task_discussion_linked')], [tuple(r)[:3] for r in rows]
            assert json.loads(rows[2][3]) == dict(seq=receipt['seq'], kind='message')
            assert json.loads(rows[3][3]) == dict(thread_id=thread, selected_task_id=child.id,
                                                 message_id=receipt['message_id'])
            assert snapshot() != before
            if i == 0:
                db.update_task(root.id, status='completed')
                assert settle_task_discussion(db, root.id) == (thread, receipt['seq'] + 1)
        with f.db._lock:
            _check_programs(_link_programs(f.conn, writer, run=f.ids.run_id), run=True)
        installed = snapshot()
        with db.shared_artifact_transaction() as conn:
            conn.execute(f'DROP INDEX {_SELECTED}')
        with db._lock:
            previous = _link_programs(db._conn, writer)
        for label, mode, scans, _, links, program in previous:
            if mode:
                assert [name for name, _ in scans] == ['task_thread_links']
                scan, pk = [block for _, block in links]
                assert [r[1] for r in scan[1:6]] == ['Rewind', 'Column', 'Ne', 'FkCounter', 'Next']
                assert scan[2][3] == 1 and scan[2][4] == scan[3][4] and scan[3][2] == pk[2][4]
                assert scan[4][3] == -1 and pk[2][1] == 'SeekGE'
            else:
                assert not scans
    old = snapshot()
    assert old == (tuple(r for r in installed[0] if r[1] != _SELECTED), installed[1])
    with closing(Database(path)) as db:
        page = index(db)
        assert snapshot() == installed
        with db._lock:
            _check_programs(_link_programs(db._conn, writer), run=False)
    with closing(Database(path)) as db:
        assert index(db) == page and snapshot() == installed
        ids = [root.id, child.id]
        assert resolve_task_discussions(db, ids) == dict.fromkeys(ids, Discussion('manual', root.id, thread))
        assert _receipt(db, child.id, body.request_key, 'b'*64) == receipt
        for sql, error in (
            ("UPDATE task_thread_links SET selected_task_id='TASK-100', state='withheld', "
             "reason='audience_changed', decided_at='now' WHERE root_task_id=?", 'immutable_task_thread_link'),
            ('DELETE FROM task_thread_links WHERE root_task_id=?', 'immutable_task_thread_link'),
            ('INSERT INTO task_thread_links SELECT * FROM task_thread_links WHERE root_task_id=?', 'task_thread_link_conflict'),
        ):
            try:
                with db.shared_artifact_transaction() as conn:
                    conn.execute(sql, (root.id,))
            except sqlite3.IntegrityError as exc:
                assert str(exc) == error
            else:
                raise AssertionError(sql)
            assert snapshot() == installed
        db.update_task(root.id, status='completed')
        assert settle_task_discussion(db, root.id) == (thread, receipt['seq'] + 1)
        posted = snapshot()
        assert settle_task_discussion(db, root.id) is None and snapshot() == posted
        msg, = db.execute("SELECT id,seq FROM thread_messages WHERE thread_id=? AND kind='system'", (thread,)).fetchall()
        assert tuple(db.execute("SELECT delayed_message_id,delayed_seq FROM task_thread_links "
            "WHERE root_task_id=? AND state='posted'", (root.id,)).fetchone()) == tuple(msg)
        audit, = db.execute("SELECT payload FROM audit_log WHERE task_id=? AND action='task_discussion_posted'",
                            (root.id,)).fetchall()
        assert json.loads(audit[0]) == dict(thread_id=thread, message_id=msg[0])
        other = 'TASK-109'
        dest = db.execute('SELECT thread_id FROM task_thread_links WHERE root_task_id=?', (other,)).fetchone()[0]
        with db.shared_artifact_transaction() as conn:
            assert db._add_thread_participant_uncommitted(dest, 'extra', added_by='founder')
            conn.execute("DELETE FROM thread_participants WHERE thread_id=? AND agent_name='extra'", (dest,))
        db.update_task(other, status='completed')
        assert settle_task_discussion(db, other) is None
        assert tuple(db.execute('SELECT state,reason FROM task_thread_links WHERE root_task_id=?', (other,)).fetchone()) == (
            'withheld', 'audience_changed')
        assert not db.execute("SELECT 1 FROM thread_messages WHERE thread_id=? AND kind='system'", (dest,)).fetchall()
        with db.shared_artifact_transaction() as conn:
            conn.execute(f'DROP INDEX {_SELECTED}')
            conn.execute(f'CREATE INDEX {_SELECTED} ON task_thread_links(root_task_id)')
    wrong = snapshot()
    try:
        with closing(Database(path)):
            raise AssertionError('conflicting index accepted')
    except ValueError as exc:
        assert str(exc) == f'task_thread_link_schema_mismatch:{_SELECTED}'
    assert snapshot() == wrong
    with closing(Database(path.with_name('reference.db'))) as db:
        initialize_complete_org_schema(db, expected_org_slug='scratch', layout='J', owner_indexed=False)
        install_thread_file_schema(db)
        install_send_schema(db)
        digests = {h: _release_schema_digest('J', h, coding_extension=True) for h in _RELEASE_REFERENCE_HISTORIES}
        assert 'unavailable' not in digests.values() and _live_schema_digest(db) == digests['fresh'], digests
    print('PASS PR2 link FK probes, upgrade, refusal, delivery and references', digests, flush=True)


def _stage_references(path: Path) -> None:
    """Observe installed schemas independently of the digest/cache implementation."""
    from types import SimpleNamespace
    from runtime.infrastructure.thread_file_operations import install_thread_file_schema
    from runtime.infrastructure.thread_message_operations import install_send_schema
    from runtime.infrastructure.workflow_coding_schema import CANONICAL_WORKFLOW_CODING_DDL
    from runtime.models import TaskRecord
    from runtime.orchestrator import authority
    from runtime.orchestrator._paths import OrgPaths

    chronological = 'v2-chronological-20260530'
    references = {}

    def digest(db: Database) -> str:
        rows = db.execute('SELECT sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY name').fetchall()
        return hashlib.sha256('\n'.join(r[0] for r in rows).encode()).hexdigest()

    def facts(db: Database) -> tuple:
        current = TaskRecord(id='TASK-503', assigned_agent='reader', brief='Review', status='in_progress')
        orch = SimpleNamespace(_db=db, _slug='scratch', _paths=OrgPaths(root=path.parent))
        policy = SimpleNamespace(id='synthetic', version=1, digest='0' * 64)
        observed, clauses = authority._server_evidence(orch, current, 'reader', policy, {})
        return orch, observed, clauses

    for history in (*authority._RELEASE_REFERENCE_HISTORIES, chronological):
        name = path.with_name(history + '.db')
        if history != 'fresh':
            with closing(sqlite3.connect(name)) as conn, conn:
                if history == chronological:
                    conn.executescript(authority._WORKFLOW_RELEASE_REFERENCE_PREIMAGE).close()
                elif history == 'v0':
                    conn.executescript(authority._RELEASE_REFERENCE_PREIMAGES[0]).close()
                else:
                    for sql in authority._RELEASE_REFERENCE_PREIMAGES[1]:
                        conn.execute(sql).close()
                    if history == 'v2-organic':
                        for table, column in (('tasks', 'note'), ('task_results', 'verdict'),
                                              ('thread_participants', 'last_resumed_seq')):
                            conn.execute(f'ALTER TABLE "{table}" DROP COLUMN "{column}"').close()
        with closing(Database(name)) as db:
            initialize_complete_org_schema(db, expected_org_slug='scratch',
                                           layout='I' if history == chronological else 'J', owner_indexed=False)
            if history == chronological:
                with db.workflow_schema_transaction() as conn:
                    _execute_ddl(conn, CANONICAL_WORKFLOW_CODING_DDL)
                    assert validate_workflow_schema(conn, expected_org_slug='scratch') == 'J'
            install_thread_file_schema(db)
            install_send_schema(db)
            for lookup in (False, True):
                if lookup:
                    db.install_stage_lookup()
                references[history, lookup] = digest(db)
                if history != 'fresh':
                    continue
                orch, observed, clauses = facts(db)
                schema = json.loads(observed['db_schema'])
                assert schema['digest'] == digest(db) and not schema['drift'] and not clauses
                assert authority._server_fact_clause(observed) is None
                snapshot = SimpleNamespace(structured_facts=observed)
                assert authority._during_attempt_drift_clause(orch, 'reader', snapshot) is None
                clause = 'esc-schema-overloaded-column'
                original = authority._release_schema_digest

                def unavailable(*args: Any, **kwargs: Any) -> str:
                    return 'unavailable' if args[1] == 'v0' else original(*args, **kwargs)

                with patch.object(authority, '_release_schema_digest', unavailable):
                    _, refused, reasons = facts(db)
                    assert reasons == [clause] and authority._server_fact_clause(refused) == clause
                with db.workflow_schema_transaction() as conn:
                    conn.execute('CREATE TABLE unrelated_schema_change(n)').close()
                _, drift, reasons = facts(db)
                assert reasons == [clause] and authority._server_fact_clause(drift) == clause
                assert json.loads(drift['db_schema'])['digest'] == digest(db) != schema['digest']
                assert authority._during_attempt_drift_clause(orch, 'reader', snapshot) == clause
                with db.workflow_schema_transaction() as conn:
                    conn.execute('DROP TABLE unrelated_schema_change').close()
                assert digest(db) == schema['digest']
                print('LEGACY actual evidence, missing member and drift', lookup, schema['digest'], flush=True)
    for order in ((False, True), (True, False)):
        with patch.object(authority, '_release_schema_digest_cache', None):
            for history in (*authority._RELEASE_REFERENCE_HISTORIES, chronological):
                assert references[history, False] != references[history, True]
                for lookup in order:
                    options = dict(coding_extension=True, stage_lookup=lookup)
                    assert authority._workflow_release_schema_digest('J', history, **options) == references[history, lookup]
                    legacy = authority._release_schema_digest('J', history, **options)
                    assert legacy == ('unavailable' if history == chronological else references[history, lookup])
            assert len(authority._release_schema_digest_cache) == len(references)
            print('REFERENCES', order, len(references), 'legacy rejected chronological', flush=True)


def _plans(ns: dict[str, Any], f: Any) -> None:
    with TemporaryDirectory() as work:
        _link_cases(ns, f, Path(work) / 'links.db')
        _stage_references(Path(work) / 'references.db')
    from scripts.workflow_run_baseline import _finish
    _finish(ns, f)
    run_id = f.ids.run_id
    ns['s5hold'](f, 1)
    # Inspect the actual bounded H cursor, including its rowid keyset order.
    # The org/id paging index does not support this order at long history.
    from runtime.workflows.sequential_task_history import read_cancellation_headroom
    traced: list[str] = []
    f.conn.execute('SAVEPOINT headroom_plan')
    try:
        budget = _ReadBudget()
        metadata = _selected_layout(f.conn, budget)
        f.conn.set_trace_callback(traced.append)
        try:
            headroom = read_cancellation_headroom(f.conn, expected_org_slug=f.org.slug,
                metadata=metadata, budget=budget)
        finally:
            f.conn.set_trace_callback(None)
        assert len(headroom['workflow_seq_runs']) == 1
        headroom_sql = [sql for sql in traced if sql.startswith('WITH candidate AS')
            and 'FROM "workflow_seq_runs"' in sql and 'engine_version=2' in sql]
        assert len(headroom_sql) == 2  # one retained run, then its empty terminal page
    finally:
        f.conn.execute('ROLLBACK TO headroom_plan')
        f.conn.execute('RELEASE headroom_plan')
    if not ns['pr2_classic']:
        # D33 cap removal: retain the H cursor/index proof above, but no eligible
        # mutation may acquire it, including a multi-addressed validation.
        from runtime.workflows.sequential_control import validate_control_write
        from runtime.workflows import sequential_task_history as selected_owner
        with ns['s5reopen'](f) as conn, patch.object(selected_owner, 'read_cancellation_headroom',
                side_effect=AssertionError('D33 cap removal: eligible mutation selected org H')):
            validate_control_write(conn, org_slug=f.org.slug, deadline=time.monotonic()+5,
                reserve_cancellation=True, run_ids=frozenset(ids.run_id for ids in f.batch_ids))
    queries = [
        ('headroom_cursor_first', headroom_sql[0], (), 'workflow_seq_headroom_runs'),
        ('headroom_cursor_end', headroom_sql[1], (), 'workflow_seq_headroom_runs'),
        ('unfinished_org', 'SELECT id FROM workflow_seq_runs WHERE org_slug=? AND state IN (\'running\',\'held\') ORDER BY id LIMIT 32', ('scratch',), 'workflow_seq_unfinished_org'),
        ('unfinished_source', "SELECT 1 FROM workflow_seq_runs WHERE source_task_id=? AND state IN ('running','held') LIMIT 1", (f.source.id,), 'workflow_seq_unfinished_source'),
        *[(table, 'SELECT * FROM workflow_seq_' + table + ' WHERE run_id=?', (run_id,), 'workflow_seq_' + table + '_run')
          for table in ('evidence', 'outputs', 'outbox', 'inbox')],
        ('pending_page', 'SELECT notification_id FROM workflow_seq_pending WHERE initiator_task_id=? AND notification_id>? ORDER BY notification_id LIMIT 32', (f.source.id, ''), 'PRIMARY KEY'),
        ('pending_exists', 'SELECT 1 FROM workflow_seq_pending WHERE initiator_task_id=? LIMIT 1', (f.source.id,), 'PRIMARY KEY'),
        ('engine1', 'SELECT source_result_id FROM workflow_seq_runs WHERE engine_version=1 LIMIT 1', (), 'workflow_seq_legacy_source_result'),
        ('retained', "SELECT task_id FROM workflow_task_ownership WHERE version=1 AND kind!='legacy' ORDER BY kind,task_id LIMIT 1", (), 'workflow_seq_retained_owners'),
        ('org_keyset', 'SELECT id FROM workflow_seq_runs WHERE id>? ORDER BY id LIMIT 32', ('',), 'sqlite_autoindex_workflow_seq_runs_1'),
        ('source_keyset', 'SELECT id FROM workflow_seq_runs WHERE source_task_id=? AND (source_result_id,start_operation_key)>(?,?) ORDER BY source_result_id,start_operation_key LIMIT 32', (f.source.id, 0, ''), 'INDEX'),
        ('join_children', "SELECT t.id FROM (SELECT ? AS id UNION ALL SELECT ?) j JOIN tasks t ON t.id=j.id WHERE t.parent_task_id=? AND t.status NOT IN ('completed','failed','cancelled','superseded')", ('missing-child-A', 'missing-child-B', f.source.id), 'sqlite_autoindex_tasks_1'),
    ]
    for name, sql, args, index in queries:
        plan = [tuple(row) for row in f.conn.execute('EXPLAIN QUERY PLAN ' + sql, args)]
        assert any(index in row[3] for row in plan), (name, plan)
        assert not any('USE TEMP B-TREE' in row[3] for row in plan), (name, plan)
        steps = 0
        def tick() -> int:
            nonlocal steps
            steps += 1
            return 0
        f.conn.set_progress_handler(tick, 1)
        try:
            rows = [tuple(row) for row in f.conn.execute(sql, args)]
        finally:
            f.conn.set_progress_handler(None, 0)
        print('PR2_PLAN ' + json.dumps(dict(query=name, plan=plan, sql=sql, steps=steps, rows=len(rows),
            provenance='real private two-run history; exact VM steps; query-only, not operation flatness')), flush=True)
    _index_growth(ns, f, [query for query in queries if query[0] in ('engine1', 'retained') or query[0].startswith('headroom_cursor')])
    _pending_growth(ns)


def _insert(conn: sqlite3.Connection, table: str, value: dict) -> None:
    conn.execute('INSERT INTO ' + table + ' (' + ','.join(value) + ') VALUES (' +
                 ','.join('?' for _ in value) + ')', tuple(value.values()))


def _probe(conn: sqlite3.Connection, name: str, sql: str, args: tuple, *, size: int,
           expected: list[tuple]) -> tuple[int, int]:
    plan = [tuple(row) for row in conn.execute('EXPLAIN QUERY PLAN ' + sql, args)]
    assert not any('USE TEMP B-TREE' in row[3] for row in plan), (name, plan)
    steps = 0
    def tick() -> int:
        nonlocal steps
        steps += 1
        return 0
    conn.set_progress_handler(tick, 1)
    try:
        rows = [tuple(row) for row in conn.execute(sql, args)]
    finally:
        conn.set_progress_handler(None, 0)
    assert rows == expected, (name, rows, expected)
    # These probes project text only, including the constant existence token.
    size_bytes = sum(len(str(value).encode('utf8')) for row in rows for value in row)
    print('PR2_SCALE ' + json.dumps(dict(query=name, size=size, plan=plan, steps=steps,
        bytes=size_bytes, rows=rows, provenance='QUERY ONLY; SQL CHECK/PK/UNIQUE/FK-valid bulk rows; '
        'not replay-certified; no operation/load/validator on this corpus')), flush=True)
    return steps, size_bytes


def _index_growth(ns: dict[str, Any], f: Any, queries: list[tuple]) -> None:
    run = dict(f.conn.execute("SELECT * FROM workflow_seq_runs WHERE state='finished' LIMIT 1").fetchone())
    event = dict(f.conn.execute('SELECT * FROM workflow_seq_events WHERE id=?', (run['last_event_id'],)).fetchone())
    totals: dict[str, list[tuple[int, int]]] = {}
    headroom_expected = {name: [tuple(row) for row in f.conn.execute(sql, args)]
        for name, sql, args, _ in queries if name.startswith('headroom_cursor')}
    f.conn.execute('SAVEPOINT query_index_corpus')
    try:
        previous = 0
        for size in (100, 1000, 10000):
            for index in range(previous, size):
                key = 'query-index-%05d' % index
                f.db._insert_task_uncommitted(ns['TaskRecord'](id=key, assigned_agent='s3_manager',
                    parent_task_id=f.source.id, team='engineering', task_type='subtask',
                    status='completed', brief='Query-only unrelated finished row'))
                _insert(f.conn, 'workflow_seq_runs', dict(run, id=key, carrier_task_id=key,
                    start_operation_key=key, last_event_id=key, visit_count=0, event_count=1))
                _insert(f.conn, 'workflow_seq_events', dict(event, id=key, run_id=key,
                    sequence=1, operation_key=key, kind='held', source_visit_id=None, source_result_id=None))
                assert tuple(f.conn.execute('SELECT version,kind,owner_id FROM workflow_task_ownership WHERE task_id=?',
                    (key,)).fetchone()) == (1, 'legacy', None)
            previous = size
            assert not list(f.conn.execute('PRAGMA foreign_key_check'))
            for positive in (False, True):
                f.conn.execute('SAVEPOINT index_answer')
                try:
                    if positive:
                        key = 'query-positive'
                        f.db._insert_task_uncommitted(ns['TaskRecord'](id=key, status='completed', brief='Query-only retained row'))
                        f.conn.execute("UPDATE workflow_task_ownership SET kind='draft',owner_id='query-owner' WHERE task_id=?", (key,))
                        _insert(f.conn, 'workflow_seq_runs', dict(run, id=key, carrier_task_id=key,
                            start_operation_key=key, last_event_id=key, state='completed', engine_version=1,
                            epoch=1, content_returns=0, assignment_snapshot_bytes=None,
                            assignment_snapshot_digest=None, assignment_generation=None,
                            terminal_outcome=None, visit_count=1, event_count=1))
                        _insert(f.conn, 'workflow_seq_events', dict(event, id=key, run_id=key,
                            sequence=1, operation_key=key, kind='admitted', engine_version=1,
                            source_visit_id=None, source_result_id=None))
                    for name, sql, args, index_name in queries:
                        plan = list(f.conn.execute('EXPLAIN QUERY PLAN ' + sql, args))
                        assert any(index_name in row[3] for row in plan), (name, plan)
                        expected = (headroom_expected[name] if name.startswith('headroom_cursor') else
                            [(run['source_result_id'],)] if name == 'engine1' else [('query-positive',)])
                        label = name + ('_one' if positive else '_none')
                        totals.setdefault(label, []).append(_probe(f.conn, label, sql, args,
                            size=size, expected=expected if positive or name.startswith('headroom_cursor') else []))
                    assert not list(f.conn.execute('PRAGMA foreign_key_check'))
                finally:
                    f.conn.execute('ROLLBACK TO index_answer')
                    f.conn.execute('RELEASE index_answer')
    finally:
        f.conn.execute('ROLLBACK TO query_index_corpus')
        f.conn.execute('RELEASE query_index_corpus')
    assert all(len(set(values)) == 1 for values in totals.values()), totals


def _pending_growth(ns: dict[str, Any]) -> None:
    from scripts.workflow_run_baseline import _finish
    totals: dict[str, list[tuple[int, int]]] = {}
    for size in (100, 1000, 10000, 100000):
        with _fixture(ns) as f:
            _finish(ns, f)
            ns['s5finish'](f, 1)
            ns['s5newsession'](f, 'query-pending')
            ns['s5page'](f, 'query-pending', write=True)
            ns['s5consume'](f, 'query-pending', dict(action='workflow_wait'), lambda: dict(wait=True))
            inbox = dict(f.conn.execute('SELECT * FROM workflow_seq_inbox LIMIT 1').fetchone())
            run = dict(f.conn.execute("SELECT * FROM workflow_seq_runs WHERE state='finished' LIMIT 1").fetchone())
            event = dict(f.conn.execute('SELECT * FROM workflow_seq_events WHERE id=?', (inbox['event_id'],)).fetchone())
            receipt = f.conn.execute('SELECT id FROM workflow_seq_consumption_receipts').fetchone()[0]
            sparse = {0, (size - 2) // 2, size - 3}
            f.conn.execute('BEGIN')
            for index in range(size - 2):
                chunk, offset = divmod(index, 1024)
                run_id = 'query-pending-run-%06d' % chunk
                event_id = 'query-pending-event-%06d' % index
                if offset == 0:
                    carrier = 'query-pending-carrier-%06d' % chunk
                    f.db._insert_task_uncommitted(ns['TaskRecord'](id=carrier, assigned_agent='s3_manager',
                        team='engineering', task_type='subtask', status='completed', parent_task_id=f.source.id,
                        brief='Query-only notification corpus'))
                    _insert(f.conn, 'workflow_seq_runs', dict(run, id=run_id, carrier_task_id=carrier,
                        start_operation_key=run_id, event_count=min(1024, size - 2 - index),
                        last_event_id='query-pending-event-%06d' % min(size - 3, index + 1023)))
                _insert(f.conn, 'workflow_seq_events', dict(event, id=event_id, run_id=run_id,
                    sequence=offset + 1, operation_key=event_id, kind='held', source_visit_id=None, source_result_id=None))
                key = 'query-pending-wake-%06d' % index
                body = json.loads(inbox['notification_bytes'])
                body.update(notification_id=key, run_id=run_id, event_id=event_id, event_sequence=offset + 1)
                raw = ns['s4bytes'](body)
                _insert(f.conn, 'workflow_seq_inbox', dict(inbox, notification_id=key, run_id=run_id,
                    event_id=event_id, notification_bytes=raw, notification_digest=hashlib.sha256(raw).hexdigest()))
                if index not in sparse:
                    f.conn.execute('INSERT INTO workflow_seq_inbox_deliveries VALUES (?,?,?)', (f.source.id, 'query-pending', key))
                    f.conn.execute('INSERT INTO workflow_seq_consumed_notifications VALUES (?,?,?,?)',
                        (f.source.id, key, 'query-pending', receipt))
            f.conn.commit()
            assert not list(f.conn.execute('PRAGMA foreign_key_check'))
            assert f.conn.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
            expected = [('query-pending-wake-%06d' % index,) for index in sorted(sparse)]
            _equal(f.conn)
            for empty in (False, True):
                if empty:
                    for key, in expected:
                        f.conn.execute('INSERT INTO workflow_seq_inbox_deliveries VALUES (?,?,?)', (f.source.id, 'query-pending', key))
                        f.conn.execute('INSERT INTO workflow_seq_consumed_notifications VALUES (?,?,?,?)',
                            (f.source.id, key, 'query-pending', receipt))
                    f.conn.commit()
                    _equal(f.conn)
                for page in (False, True):
                    sql = ('SELECT notification_id FROM workflow_seq_pending WHERE initiator_task_id=? '
                           'AND notification_id>? ORDER BY notification_id LIMIT 32' if page else
                           'SELECT 1 FROM workflow_seq_pending WHERE initiator_task_id=? LIMIT 1')
                    args = (f.source.id, '') if page else (f.source.id,)
                    name = ('pending_page' if page else 'pending_exists') + ('_none' if empty else '_sparse')
                    result = _probe(f.conn, name, sql, args, size=size,
                        expected=[] if empty else expected if page else [(1,)])
                    totals.setdefault(name, []).append(result)
    # Notification keys have constant width, so projected bytes are flat too.
    assert all(len(set(values)) == 1 for values in totals.values()), totals


def _live_child_index(ns: dict[str, Any], f: Any) -> None:
    expected = "CREATE INDEX workflow_seq_live_children ON tasks(parent_task_id,created_at) WHERE status NOT IN ('completed','failed','cancelled','superseded')"
    stored = f.conn.execute("SELECT sql FROM sqlite_schema WHERE name='workflow_seq_live_children'").fetchone()
    assert stored is not None and ' '.join(stored[0].split()) == expected, 'live-child index missing or changed'
    f.db.insert_task(ns['TaskRecord'](id='ordinary-live', parent_task_id=f.source.id,
        assigned_agent='s3_developer', team='engineering', brief='Live ordinary query input'))
    sql = ("SELECT id FROM tasks INDEXED BY workflow_seq_live_children WHERE parent_task_id=? "
        "AND status NOT IN ('completed','failed','cancelled','superseded') AND NOT EXISTS "
        "(SELECT 1 FROM workflow_seq_runs r WHERE r.carrier_task_id=tasks.id) ORDER BY created_at LIMIT 257")
    costs, previous = [], 0
    for size in (1, 40, 1000, 10000):
        with f.db.workflow_schema_transaction():
            for index in range(previous, size):
                f.db._insert_task_row_uncommitted(ns['TaskRecord'](id='terminal-query-%05d' % index,
                    parent_task_id=f.source.id, status='completed', brief='Query-only native history'))
        previous = size
        costs.append(_probe(f.conn, 'live_children', sql, (f.source.id,), size=size, expected=[('ordinary-live',)]))
        assert costs[-1][1] == costs[0][1] and abs(costs[-1][0] - costs[0][0]) <= 8, costs
    # An old org's generic constructor never adds this workflow-owned index.
    with _fixture(ns, pending=False) as old:
        before = tuple(old.conn.iterdump())
        old.db.close()
        reopened = Database(old.db.db_path)
        try:
            assert reopened._conn.execute("SELECT 1 FROM sqlite_schema WHERE name='workflow_seq_live_children'").fetchone() is None
            assert tuple(reopened._conn.iterdump()) == before
        finally:
            reopened.close()


def run_layout_cases(ns: dict[str, Any], selected: str) -> None:
    if selected == 'metadata-limit':
        _metadata_limit(ns)
    elif selected == 'compatibility':
        outcomes = []
        for pending in (False, True):
            with _fixture(ns, pending=pending) as f:
                memory = _readers(f)
                retained_code = _retained_refusal(ns, f)
                ns['s5release'](f)
                ns['s5finish'](f, 0)
                ns['s5finish'](f, 1)
                pending_readers = _readers(f)
                ns['s5newsession'](f, 'compatibility-page')
                page = ns['s5page'](f, 'compatibility-page', write=True)
                ns['s5consume'](f, 'compatibility-page', dict(action='workflow_wait'), lambda: dict(wait=True))
                _readers(f)
                outcomes.append((page, retained_code, memory, pending_readers, [tuple(row) for row in f.conn.execute('SELECT state,progress,terminal_outcome FROM workflow_seq_runs ORDER BY id')]))
                assert read_sequential_layout(f.conn).pending is pending
                if pending:
                    _equal(f.conn)
                else:
                    assert not f.conn.execute("SELECT 1 FROM sqlite_schema WHERE name='workflow_seq_pending'").fetchone()
        assert outcomes[0] == outcomes[1], 'healthy old/new business answers diverged'
    else:
        with _fixture(ns) as f:
            if selected == 'live-index':
                _live_child_index(ns, f)
            elif selected == 'triggers':
                _triggers(ns, f)
            elif selected == 'rollback':
                _rollback(ns, f)
            elif selected == 'corruption':
                _corruption(ns, f)
            elif selected == 'plans':
                _plans(ns, f)
            elif selected == 'readers':
                _readers(f)
                ns['s5release'](f)
                ns['s5hold'](f)
                _readers(f)
                _retained(ns, f)
            else:
                raise AssertionError(selected)
    print('PASS PR2 layout', selected, flush=True)


def _metadata_limit(ns: dict[str, Any]) -> None:
    """Keep the classic refusal diagnostic and prove bounded batch metadata."""
    from scripts.workflow_run_baseline import _batch, _finish
    from runtime.workflows import sequential_start_metadata as owner
    from runtime.workflows.sequential_refusals import HistoryRefusal
    from runtime.workflows._read_exhaustion import ReadExhaustion
    original = owner.recognized_start
    observations = []
    classic = ns['pr2_classic']
    def observe(*args: Any, **kwargs: Any) -> bool:
        result = original(*args, **kwargs)
        error = sys.exception()
        pending, seen = [error], set()
        while pending:
            current = pending.pop()
            if current is None or id(current) in seen:
                continue
            seen.add(id(current))
            if isinstance(current, ReadExhaustion):
                meter = current.allowance
                observations.append(dict(dimension=current.dimension, requested=current.requested,
                    remaining=current.remaining, meter=type(meter).__module__ + '.' + type(meter).__qualname__,
                    bytes=meter.consumed, work=meter.traversed, rows=meter.accepted_rows,
                    result_id=kwargs['result_id'],
                    callers=[frame.name for frame in traceback.extract_stack()
                        if frame.name in ('_native_metadata', '_read_retained_coding', 'read_write_history',
                            'read_cancellation_headroom', 'read_sequential_history', 'preflight_start_uncommitted')]))
            pending += [current.__cause__, current.__context__]
        return result

    # _batch commits its synthetic result separately. Capture the actual writer
    # entry, including that result, before admission acquires its temporary lease.
    work = _ReadBudget.work
    entry = ()
    failed_work = None

    def observe_work(budget: _ReadBudget, units: int) -> None:
        nonlocal failed_work
        before = budget.traversed
        try:
            work(budget, units)
        except HistoryRefusal:
            failed_work = (budget, before, units)
            raise

    with ns['s5fixture'](admitted=False, recoveries=2) as f, patch.object(owner, 'recognized_start', observe):
        writer = f.org.workflow_authority.admission_writer

        @contextmanager
        def capture_entry(capture: Any) -> Iterator[sqlite3.Connection]:
            nonlocal entry
            assert not f.db.in_transaction
            with f.db.coherent_read_view() as reader:
                entry = tuple(reader.iterdump())
            with writer(capture) as conn, patch.object(_ReadBudget, 'work', observe_work):
                assert conn.execute('SELECT count(*) FROM workflow_publication_leases').fetchone()[0] == 1
                try:
                    yield conn
                except HistoryRefusal:
                    assert conn.execute('SELECT count(*) FROM workflow_seq_runs WHERE source_result_id=?',
                        (f.actor.result_row_id,)).fetchone()[0] == 1
                    raise

        for count in range(1, 33):
            tag = 'metadata-diagnostic-%06d' % count
            try:
                if classic and count == 16:
                    queued = tuple(f.queue._queue._queue)
                    with patch.object(f.org.workflow_authority, 'admission_writer', capture_entry):
                        _batch(ns, f, tag)
                else:
                    _batch(ns, f, tag)
            except HistoryRefusal as exc:
                assert classic and count == 16, (count, str(exc))
                assert str(exc) == 'workflow_seq_read_work_exhausted', str(exc)
                assert not observations, observations
                cause = exc.__cause__
                assert isinstance(cause, ReadExhaustion) and cause.code == str(exc)
                assert (cause.dimension, cause.requested, cause.remaining) == ('work', 1, 0)
                meter = cause.allowance
                assert type(meter) is _ReadBudget and (meter.traversed, meter.traversal_limit) == (65537, 65536)

                # The prospective reserve and resulting admission share a refusal
                # code. Only the latter may stop this frozen classic fixture.
                callers = [frame.name for frame in traceback.extract_tb(exc.__traceback__)]
                index = callers.index('admit_batch_uncommitted')
                assert callers[index:index + 5] == ['admit_batch_uncommitted', 'validate_selected_run_uncommitted',
                    'validate_control_write', '_reserve_generic_cancellation', 'observe_work'], callers
                assert failed_work is not None and failed_work[0] is meter
                assert failed_work[1:] == (61758, 4096), failed_work[1:]

                assert not f.db.in_transaction
                with f.db.coherent_read_view() as reader:
                    assert tuple(reader.iterdump()) == entry
                assert tuple(f.queue._queue._queue) == queued
                with ns['s5reopen'](f) as conn:
                    assert conn.execute('PRAGMA foreign_keys').fetchone()[0] == 1
                    assert not conn.execute('PRAGMA foreign_key_check').fetchall()
                    assert tuple(conn.iterdump()) == entry
                    assert not conn.execute('SELECT 1 FROM workflow_publication_leases').fetchone()
                    assert not conn.execute('SELECT 1 FROM workflow_seq_runs WHERE source_result_id=?',
                        (f.actor.result_row_id,)).fetchone()
                    assert len(read_sequential_history(conn, expected_org_slug='scratch').run_ids) == count - 1
                    unfinished = conn.execute("SELECT count(*) FROM workflow_seq_runs WHERE state!='finished' "
                        "OR terminal_outcome IS NOT 'completed'").fetchone()[0]
                    assert unfinished == 0
                    assert conn.execute('SELECT count(*) FROM workflow_seq_inbox').fetchone()[0] == count - 1
                    assert conn.execute('SELECT count(*) FROM workflow_seq_consumed_notifications').fetchone()[0] == count - 1
                    unconsumed = conn.execute('SELECT count(*) FROM workflow_seq_inbox AS i WHERE NOT EXISTS '
                        '(SELECT 1 FROM workflow_seq_consumed_notifications AS c '
                        'WHERE c.initiator_task_id=i.initiator_task_id AND c.notification_id=i.notification_id)').fetchone()[0]
                    assert unconsumed == 0
                print('PR2_METADATA_LIMIT ' + json.dumps(dict(start=count, code=str(exc),
                    causes=[dict(dimension=cause.dimension, requested=cause.requested, remaining=cause.remaining,
                        meter=type(meter).__module__ + '.' + type(meter).__qualname__,
                        bytes=meter.consumed, work=meter.traversed, rows=meter.accepted_rows,
                        work_before=failed_work[1], reserve=failed_work[2], limit=meter.traversal_limit,
                        result_id=f.actor.result_row_id, callers=callers[index:index + 4])],
                    unfinished=unfinished, unconsumed=unconsumed,
                    provenance='classic post-insert cancellation reserve; real private writers; unchanged meters/gates')), flush=True)
                return
            _finish(ns, f)
            sid = 'metadata-consume-%06d' % count
            ns['s5newsession'](f, sid)
            ns['s5page'](f, sid, write=True)
            ns['s5consume'](f, sid, dict(action='workflow_wait'), lambda: dict(wait=True))
        assert not classic, 'diagnostic did not reach the baseline refusal'
        assert not observations, observations
        assert f.conn.execute('SELECT count(*) FROM workflow_seq_runs').fetchone()[0] == 32
        assert f.conn.execute("SELECT count(*) FROM workflow_seq_runs WHERE state!='finished'").fetchone()[0] == 0
        assert f.conn.execute('SELECT count(*) FROM workflow_seq_inbox').fetchone()[0] == 32
        assert f.conn.execute('SELECT count(*) FROM workflow_seq_consumed_notifications').fetchone()[0] == 32
        assert f.conn.execute('SELECT count(*) FROM workflow_seq_pending').fetchone()[0] == 0
        assert not f.conn.execute('PRAGMA foreign_key_check').fetchall()
        print('PASS PR2 bounded batch metadata: 32 finished and consumed; no hidden exhaustion', flush=True)
