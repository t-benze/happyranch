"""Authoring in the private workflow schema venue, using the pinned translator."""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
import hashlib
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
from threading import Barrier
import time
from typing import Any, Iterator
from unittest.mock import patch

from runtime.infrastructure.database import Database
from runtime.infrastructure.workflow_schema import _execute_ddl, initialize_complete_org_schema
from runtime.infrastructure.workflow_sequential_schema import (
    AUTHOR_DDL, AUTHOR_TABLES, CANONICAL_WORKFLOW_SEQUENTIAL_PENDING_DDL,
)
from runtime.workflows import sequential_authoring as owner
from runtime.workflows.sequential_builtin import SequentialBuiltinStore, inspect_definition, preset_catalog
from runtime.workflows.sequential_contracts import DefinitionPin, GenericDefinitionPin
from runtime.workflows.sequential_author_document import translate as prepared
from runtime.workflows.sequential_history import _bytes, _ReadBudget, read_sequential_layout, read_sequential_history
from runtime.workflows.sequential_run_validation import _selected_layout
from runtime.workflows.sequential_settings import AdmissionCommand, GenericSettingsCommand, settings_operation
from runtime.workflows.sequential_setup_history import read_setup_history
from scripts.workflow_pending_layout_cases import _classic_fixture

ORG = 'scratch'
A, B, C, D = ('n_' + f'{i:016x}' for i in range(1, 5))


def save(number=1, previous=None):
    ids = [A, B, C] if previous is None else [C, A, D]
    nodes = [dict(key=node[2:], name='Renamed' if previous and node == A else node,
                  responsibilities='Check the result', paths=[dict(label='Next', to=dict(kind='auto'))])
             for node in ids]
    return dict(format='org-workflow-save@1', operation_key=f'{number:032x}', submitted_revision='e' * 32,
                identity=previous['identity'] if previous else None, base_version=previous['version'] if previous else 0,
                document=dict(format='org-workflow@1', name='Coding', nodes=nodes))


def retire(previous, number=50):
    return dict(format='org-workflow-retire@1', operation_key=f'{number:032x}', submitted_revision='d' * 32,
                identity=previous['identity'], base_version=previous['version'],
                definition_digest=previous['definition_digest'])


def refused(call, code=None):
    try:
        call()
    except (ValueError, sqlite3.Error, OSError, RuntimeError) as error:
        if code:
            assert code in str(error), (error, code)
    else:
        raise AssertionError(('unexpected acceptance', code))


def publish(f, command, compiler=prepared):
    return asyncio.run(owner.author_operation(f.org, _bytes(command), compiler, lambda: None))


def prepare(command):
    return owner.prepare_save(ORG, command, prepared) if 'document' in command else None


def race(f, left, right):
    path = f.conn.execute('PRAGMA database_list').fetchone()[2]
    barrier = Barrier(2)

    def competing(command):
        with closing(sqlite3.connect(path, timeout=5)) as conn:
            conn.execute('PRAGMA foreign_keys=ON')
            staged = prepare(command)
            barrier.wait(timeout=5)
            try:
                with conn:
                    conn.execute('BEGIN IMMEDIATE')
                    return owner.publish_uncommitted(conn, ORG, _bytes(command), staged)
            except ValueError as exc:
                assert 'base_version_stale' in str(exc), exc
                return None

    with ThreadPoolExecutor(2) as pool:
        return list(pool.map(competing, (left, right)))


def snapshot(conn):
    return tuple(conn.iterdump())


def check_history(conn):
    return read_sequential_history(conn, expected_org_slug=ORG)


def writer(f):
    conn = f.conn
    for i, (caps, expected) in enumerate((({A: 1, B: 0}, {A: 1}), (None, None), ({}, {}), ({B: 0}, {}))):
        command = save(10 * i + 1)
        original, same = race(f, command, command)
        assert original == same and original['generation'] == original['version'] == 1
        assert original['identity'].startswith('org/scratch/') and len(original['identity']) == 44
        row = conn.execute('SELECT snapshot_bytes FROM workflow_seq_settings WHERE id=?',
                           (original['settings_id'],)).fetchone()
        saved = json.loads(row[0])
        assert saved['admission'] == 'Disabled' and 'bindings' not in saved
        assert saved['limits'] == dict(max_visits=64, max_events=4096, max_recoveries=4)
        limits = dict(max_visits=23, max_events=300, max_recoveries=3)
        if caps is not None:
            limits['node_revisions'] = caps
        for change in (
            AdmissionCommand(format='workflow-sequential-admission@1', operation_key=f'allow-{i}',
                             expected_generation=1, definition=saved['definition'], admission='Allowed'),
            GenericSettingsCommand(format='workflow-sequential-settings-put@2', operation_key=f'caps-{i}',
                                   expected_generation=2, definition=saved['definition'], limits=limits),
        ):
            asyncio.run(settings_operation(f.org, key=change.operation_key, command=change,
                                           revalidate=lambda: None, kind=change.format))
        edits = [save(10 * i + n, original) for n in (2, 3)]
        results = race(f, *edits)
        assert results.count(None) == 1, 'S2a stale edit committed'
        edit = next(r for r in results if r)
        assert edit['generation'] == 4 and edit['version'] == 2
        document, graph = conn.execute('SELECT v.document_bytes,d.definition_bytes FROM workflow_seq_author_versions v '
            'JOIN workflow_seq_definitions d ON d.id=v.definition_id WHERE v.definition_id=?',
            (edit['definition_id'],)).fetchone()
        assert json.loads(document) == edits[0]['document']
        assert [(n['id'], n['limits']['revisions']) for n in json.loads(graph)['nodes']] == [(C, 2), (A, 2), (D, 2)]
        generations = conn.execute('SELECT generation,snapshot_bytes FROM workflow_seq_settings s JOIN '
            'workflow_seq_settings_operations o ON s.id=o.settings_id WHERE definition_identity=? ORDER BY generation',
            (edit['identity'],)).fetchall()
        assert [row[0] for row in generations] == [1, 2, 3, 4]
        updated = json.loads(generations[-1][1])
        if expected is not None:
            limits['node_revisions'] = expected
        assert updated['limits'] == limits and updated['admission'] == 'Allowed'
        assert updated['definition']['definition_digest'] == edit['definition_digest'] and 'bindings' not in updated
        retired = retire(edit, 10 * i + 4)
        left, right = race(f, retired, retired)
        assert left == right and left['action'] == 'retire'
        assert conn.execute('SELECT count(*) FROM workflow_seq_retirements WHERE identity=?',
                            (edit['identity'],)).fetchone()[0] == 1
        before = snapshot(conn)
        assert publish(f, command) == original and publish(f, retired) == left
        for altered in (dict(command, base_version=2), dict(command, submitted_revision='a'*32),
                        dict(command, document=dict(command['document'], name='Changed')),
                        dict(command, identity=edit['identity']), dict(retired, operation_key=command['operation_key']),
                        dict(retired, definition_digest='b'*64)):
            refused(lambda: publish(f, altered), 'operation_conflict')
        refused(lambda: publish(f, save(99, edit)), 'retired')
        assert before == snapshot(conn), 'S3a replay or refusal wrote storage'
        assert conn.execute('SELECT count(*) FROM workflow_seq_author_operations').fetchone()[0] == 3 * (i+1)
    check_history(conn)
    print('PASS S2a S3a CAS, omitted/empty/surviving caps, concurrent exact replay and changed-key conflicts')


def rollback(f):
    conn = f.conn
    first = publish(f, save())
    for command, tables in ((save(2, first), ('definitions', 'settings', 'settings_operations', 'author_operations', 'author_versions')),
                            (retire(first), ('author_operations', 'retirements'))):
        before = snapshot(conn)
        for target in (*tables, 'commit'):
            observed = []
            def deny(action, name, verb, db, source):
                if ((action == sqlite3.SQLITE_INSERT and name == 'workflow_seq_' + target)
                        or (target == 'commit' and action == sqlite3.SQLITE_TRANSACTION and name == 'COMMIT')):
                    observed.append(target)
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK
            conn.execute('BEGIN IMMEDIATE')
            conn.set_authorizer(deny)
            try:
                with conn:
                    owner.publish_uncommitted(conn, ORG, _bytes(command), prepare(command))
            except sqlite3.DatabaseError:
                assert observed == [target]
            else:
                raise AssertionError(('S5a missing insert/commit', target))
            finally:
                conn.set_authorizer(None)
            assert not conn.in_transaction and before == snapshot(conn), target
        # Exercise the production transaction owner too, at its final
        # attachment check after the last link and before commit.
        def reject_final():
            if conn.execute('SELECT 1 FROM workflow_seq_author_operations WHERE operation_key=?',
                            (command['operation_key'],)).fetchone():
                raise RuntimeError('attachment changed')
        refused(lambda: asyncio.run(owner.author_operation(f.org, _bytes(command), prepared, reject_final)),
                'attachment changed')
        # Native reservation/lease audit belongs to its original owner.
        def business(rows):
            return [r for r in rows if r.startswith('INSERT INTO "workflow_')]
        assert business(snapshot(conn)) == business(before)
    print('PASS S5a all publication boundaries rolled back')


def run_author_case(ns, name):
    if name == 'author_register':
        return registration(ns)
    if name == 'author_rowids':
        return migration_rowids(ns)
    with ns['s5fixture']() as f:
        if name == 'author_writer':
            writer(f)
        elif name == 'author_guards':
            rollback(f)
            guards(f)
        elif name == 'author_layout':
            layouts(ns, f)
        elif name == 'author_migration':
            migration(ns)
        elif name == 'author_pins':
            pins(ns, f)
        elif name == 'author_routes':
            routes(ns, f)
        else:
            raise AssertionError(name)


def guards(f):
    conn = f.conn
    first = publish(f, save(3))
    publish(f, retire(first))
    # Unoccupied values with real FK targets, including a free definition,
    # settings row and operation. Test every competing unique route separately.
    collisions(conn)
    with conn:
        target_fixture(conn)
    assert check_history(conn).layout.authoring == 2
    collisions(conn)


def collisions(conn: sqlite3.Connection) -> None:
    for recursive in (0, 1):
        conn.execute(f'PRAGMA recursive_triggers={recursive}')
        for suffix, routes in (
                ('definitions', ['id', 'identity version', 'definition_digest']),
                ('author_operations', ['org_slug principal operation_key']),
                ('author_versions', ['org_slug identity version', 'definition_id', 'settings_id',
                                     'org_slug principal operation_key']),
                ('retirements', ['org_slug identity', 'org_slug principal operation_key'])):
            table = 'workflow_seq_' + suffix
            row = dict(conn.execute(f'SELECT rowid,* FROM {table} LIMIT 1').fetchone())
            candidate = dict(row)
            del candidate['rowid']
            if suffix == 'definitions':
                candidate.update(id='unused', identity='release/example/example', definition_digest='a'*64,
                                 definition_bytes=b'changed')
            else:
                candidate.update(operation_key='f'*32)
                if suffix != 'author_operations':
                    candidate.update(identity='org/scratch/' + 'f'*32, definition_id='s3-definition')
                    if suffix == 'author_versions':
                        candidate.update(settings_id='s3-settings')
                    conn.execute('INSERT INTO workflow_seq_author_operations SELECT org_slug,principal,?,action,'
                                 'submitted_revision,request_digest,receipt_bytes,receipt_digest '
                                 'FROM workflow_seq_author_operations LIMIT 1', ('f'*32,))
            before = snapshot(conn)
            for sql in (f'UPDATE {table} SET rowid=rowid', f'DELETE FROM {table}'):
                refused(lambda: conn.execute(sql), 'immutable')
            for verb in ('REPLACE', 'INSERT OR REPLACE'):
                for route in [*routes, 'rowid', '_rowid_', 'oid']:
                    values = dict(candidate)
                    for field in route.split():
                        values[field] = row['rowid' if field in ('_rowid_', 'oid') else field]
                    sql = f"{verb} INTO {table} ({','.join(values)}) VALUES ({','.join('?'*len(values))})"
                    refused(lambda: conn.execute(sql, tuple(values.values())), 'history collision')
                    assert snapshot(conn) == before and not conn.execute('PRAGMA foreign_key_check').fetchall()
            def insert(values: dict) -> None:
                conn.execute(f"INSERT INTO {table} ({','.join(values)}) VALUES ({','.join('?'*len(values))})",
                             tuple(values.values()))

            refused(lambda: insert(dict(candidate, rowid=-1)), 'reserved' if suffix == 'definitions' else 'CHECK')
            if suffix in ('retirements', 'author_versions'):
                refused(lambda: insert(dict(candidate, operation_key='a'*32)), 'FOREIGN KEY')
            if 'publication_revision' in candidate:
                for invalid in (None, 0, 3, 1.5):
                    refused(lambda: insert(dict(candidate, publication_revision=invalid)))
                refused(lambda: insert(dict(candidate, principal='agent:editor', version=2, base_version=1)), 'CHECK')
            assert snapshot(conn) == before
            insert(candidate)
            conn.rollback()
    print('PASS I2a collisions on every unique key and rowid alias with recursive triggers OFF and ON')


@contextmanager
def rollback_damage(conn):
    conn.execute('SAVEPOINT damage')
    try:
        yield
    finally:
        conn.execute('ROLLBACK TO damage')
        conn.execute('RELEASE damage')


def historical(path, *, expected_org_slug):
    database = _classic_fixture(path, expected_org_slug=expected_org_slug)
    with database.workflow_schema_transaction() as conn:
        _execute_ddl(conn, CANONICAL_WORKFLOW_SEQUENTIAL_PENDING_DDL)
    return database


# Private fixture built from the predecessor, independent of the new reference.
REVISION = "publication_revision INTEGER NOT NULL CHECK(publication_revision IN (1,2)),"
TARGET = AUTHOR_DDL.replace("CHECK(principal='founder' OR version=1),",
    REVISION + "\n  CHECK(principal='founder' OR publication_revision=2 OR version=1),")


def target_fixture(conn: sqlite3.Connection, ddl: str = TARGET) -> None:
    table = 'workflow_seq_author_versions'
    rows = list(conn.execute(f'SELECT rowid,* FROM {table} ORDER BY rowid'))
    conn.execute(f'DROP TABLE {table}')
    _execute_ddl(conn, ddl[ddl.index('CREATE TABLE '+table):ddl.index('CREATE TABLE workflow_seq_retirements')])
    for line in ddl.splitlines():
        if line.startswith('CREATE TRIGGER '+table):
            conn.execute(line)
    conn.executemany(f"INSERT INTO {table} (rowid," + ','.join(
        r[1] for r in conn.execute(f'PRAGMA table_info({table})')) + ") VALUES (" + ','.join('?'*15) + ")",
        [(*row, 1) for row in rows])
    assert [tuple(r) for r in conn.execute(f'SELECT rowid,* FROM {table} ORDER BY rowid')] == [
        (*row, 1) for row in rows]


def encoded(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()


def digest(value: bytes) -> str:
    return sha256(value).hexdigest()


def setting_fixture(conn: sqlite3.Connection, principal: str, key: str, definition: str,
                    snapshot: dict, generation: int) -> str:
    suffix = digest(encoded([ORG, principal, key]))
    sid, oid = 'seq-settings-' + suffix, 'seq-settings-operation-' + suffix
    raw = encoded(snapshot)
    request = encoded(dict(format='workflow-sequential-settings-operation-storage@1', principal=principal,
        operation_key=key, settings_id=sid, expected_generation=generation-1, snapshot_digest=digest(raw)))
    receipt = encoded(dict(format='workflow-sequential-settings-receipt-storage@1', operation_id=oid,
        settings_id=sid, generation=generation, snapshot_digest=digest(raw)))
    conn.execute('INSERT INTO workflow_seq_settings VALUES (?,?,?,?,?,?,?)',
        (sid, ORG, definition, snapshot['definition']['identity'], generation, raw, digest(raw)))
    conn.execute('INSERT INTO workflow_seq_settings_operations VALUES (?,?,?,?,?,?,?,?,?)',
        (oid, ORG, principal, key, request, digest(request), sid, receipt, digest(receipt)))
    return sid


def publication_fixture(conn: sqlite3.Connection, identity: str, version: int, revision: int,
                        actor: str, number: int, generation: int, admission: str, limits: dict) -> tuple:
    principal = 'agent:' + actor if actor else 'founder'
    command = save(number, dict(identity=identity, version=version-1) if version > 1 else None)
    command['format'] = f'org-workflow-save@{revision}'
    key = command['operation_key']
    document = encoded(command['document'])
    compiled = prepared(document, identity, version)
    pin = compiled.pin
    definition = 'seq-definition-' + digest(encoded([digest(compiled.raw)]))
    conn.execute('INSERT INTO workflow_seq_definitions VALUES (?,?,?,?,?,?,?,?,?,?)',
        (definition, identity, version, compiled.raw, digest(compiled.raw), digest(document),
         pin.compiler, pin.validator, pin.interpreter, pin.capabilities))
    snapshot = dict(format='workflow-sequential-settings-storage@2', definition=pin.model_dump(mode='json'),
                    limits=limits, admission=admission)
    internal = 'author-save/' + digest(encoded([ORG, principal, key] if actor else [ORG, key]))
    sid = setting_fixture(conn, principal if revision == 2 else 'founder', internal, definition, snapshot, generation)
    receipt = dict(format='org-workflow-receipt@3' if revision == 2 else
                   'org-workflow-receipt@2' if actor else 'org-workflow-receipt@1',
                   org_slug=ORG, principal=principal, operation_key=key, action='save',
                   submitted_revision=command['submitted_revision'], request_digest=digest(encoded(command)),
                   target=command['identity'], base_version=version-1, identity=identity, version=version,
                   definition_id=definition, definition_digest=digest(compiled.raw), source_digest=digest(document),
                   settings_id=sid, generation=generation)
    if actor:
        receipt.update(provenance=dict(agent_id=actor, task_id=f'TASK-{number}', session_id=f'synthetic-{actor}'))
    if revision == 2:
        receipt.update(publication_revision=2, admission=admission)
    raw = encoded(receipt)
    conn.execute('INSERT INTO workflow_seq_author_operations VALUES (?,?,?,?,?,?,?,?)',
        (ORG, principal, key, 'save', command['submitted_revision'], digest(encoded(command)), raw, digest(raw)))
    conn.execute('INSERT INTO workflow_seq_author_versions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
        (ORG, principal, key, identity, version, version-1, definition, sid,
         (C if version == 1 else D)[2:], 'org-workflow@1', 1, document, digest(document), revision))
    return receipt, snapshot


def mixed_history(ns: dict, f: Any) -> None:
    from runtime.workflows.sequential_author_views import _read
    from runtime.workflows.sequential_run_validation import _original_pins, _pins

    conn = f.conn
    left, right = ('org/scratch/' + k*32 for k in 'ab')
    defaults = dict(max_visits=64, max_events=4096, max_recoveries=4)
    caps = dict(max_visits=12, max_events=1000, max_recoveries=2, node_revisions={A: 1, B: 1})
    retained = dict(caps, node_revisions={A: 1})
    with conn:
        first, initial = publication_fixture(conn, left, 1, 1, 'creator', 40, 1, 'Disabled', defaults)
        setup = setting_fixture(conn, 'founder', 'author-save/legacy', first['definition_id'],
                                dict(initial, limits=caps), 2)
        edit, _ = publication_fixture(conn, left, 2, 2, 'editor', 40, 3, 'Disabled', retained)
        latest, last = publication_fixture(conn, left, 3, 1, '', 40, 4, 'Disabled', retained)
        created, _ = publication_fixture(conn, right, 1, 2, '', 41, 1, 'Allowed', defaults)
        new, _ = publication_fixture(conn, right, 2, 2, 'editor', 41, 2, 'Allowed', defaults)
    lookup = dict(key='author-save/legacy', kind='workflow-sequential-settings-put@2', revalidate=lambda: None)
    prior = asyncio.run(settings_operation(f.org, command=None, **lookup))
    assert prior.original.id == setup and prior.original.generation == 2
    assert asyncio.run(settings_operation(f.org, command=prior.command, **lookup)) == prior
    with ns['s5reopen'](f) as reader:
        check_history(reader)
        read_sequential_history(reader, expected_org_slug=ORG, startup=True)
        meta = _selected_layout(reader, _ReadBudget())
        for expected in (first, edit, latest, created, new):
            actual = owner._operation(reader, ORG, expected['operation_key'], _ReadBudget(), expected['principal'])
            assert actual[1] == expected
            _original_pins(reader, meta, org_slug=ORG, definition_id=expected['definition_id'],
                           settings_id=expected['settings_id'], budget=_ReadBudget())
        refused(lambda: _pins(reader, meta, org_slug=ORG, definition_id=edit['definition_id'],
                              settings_id=edit['settings_id'], budget=_ReadBudget()), 'settings_generation_stale')
        _pins(reader, meta, org_slug=ORG, definition_id=new['definition_id'],
              settings_id=new['settings_id'], budget=_ReadBudget())
        page = _read(reader, ORG, _ReadBudget(), 'detail', latest['definition_id'])
        assert page['created_by'] == dict(kind='agent', agent_id='creator', task_id='TASK-40')
        assert 'session_id' not in encoded(page).decode()
    with rollback_damage(conn):
        orphan = setting_fixture(conn, 'agent:editor', 'author-save/'+'0'*64, latest['definition_id'], last, 5)
        refused(lambda: check_history(conn))
        refused(lambda: _original_pins(conn, meta, org_slug=ORG, definition_id=latest['definition_id'],
                                      settings_id=orphan, budget=_ReadBudget()))
    # Keep the immutable shape intact at the consuming boundary. The
    # settings below are internally consistent, but not the inherited ones.
    for admission, limits, generation in (('Allowed', retained, 5), ('Disabled', caps, 5),
                                          ('Disabled', dict(retained, node_revisions={}), 5),
                                          ('Disabled', retained, 6)):
        with rollback_damage(conn):
            bad, _ = publication_fixture(conn, left, 4, 2, 'next', 45, generation, admission, limits)
            refused(lambda: check_history(conn))
            refused(lambda: _original_pins(conn, meta, org_slug=ORG, definition_id=bad['definition_id'],
                                          settings_id=bad['settings_id'], budget=_ReadBudget()))
    for table, column, value, key, victim in (
            ('author_versions', 'publication_revision', 1, 'definition_id', created['definition_id']),
            ('author_versions', 'high_water', 'f'*16, 'definition_id', edit['definition_id']),
            ('settings_operations', 'principal', 'founder', 'settings_id', edit['settings_id']),
            ('settings_operations', 'receipt_digest', '0'*64, 'settings_id', edit['settings_id']),
            ('settings', 'definition_id', created['definition_id'], 'id', edit['settings_id'])):
        with rollback_damage(conn):
            trigger = f'workflow_seq_{table}_no_update'
            sql = conn.execute('SELECT sql FROM sqlite_schema WHERE name=?', (trigger,)).fetchone()[0]
            conn.execute('DROP TRIGGER '+trigger)
            conn.execute(f'UPDATE workflow_seq_{table} SET {column}=? WHERE {key}=?', (value, victim))
            conn.execute(sql)
            damaged_pin = created if victim == created['definition_id'] else edit
            refused(lambda: check_history(conn))
            refused(lambda: _original_pins(conn, meta, org_slug=ORG, definition_id=damaged_pin['definition_id'],
                                          settings_id=damaged_pin['settings_id'], budget=_ReadBudget()))
    for damaged in (dict(edit, admission='Allowed'), dict(edit, generation=2), dict(edit, publication_revision=1),
                    dict(edit, format='org-workflow-receipt@2'), dict(edit, principal='founder'),
                    dict(edit, provenance=dict(edit['provenance'], agent_id='creator')),
                    dict(edit, settings_id=new['settings_id']), dict(edit, unknown=True), None):
        with rollback_damage(conn):
            raw = encoded(damaged) if damaged else encoded(edit)+b' '
            trigger = 'workflow_seq_author_operations_no_update'
            sql = conn.execute('SELECT sql FROM sqlite_schema WHERE name=?', (trigger,)).fetchone()[0]
            conn.execute('DROP TRIGGER '+trigger)
            conn.execute('UPDATE workflow_seq_author_operations SET receipt_bytes=?, receipt_digest=? '
                         'WHERE principal=? AND operation_key=?', (raw, digest(raw), edit['principal'], edit['operation_key']))
            conn.execute(sql)
            refused(lambda: check_history(conn))
            refused(lambda: _original_pins(conn, meta, org_slug=ORG, definition_id=edit['definition_id'],
                                          settings_id=edit['settings_id'], budget=_ReadBudget()))
    with rollback_damage(conn):
        # Preserve a deliberately empty map across an intervening Setup.
        setting_fixture(conn, 'founder', 'empty-caps', latest['definition_id'],
                        dict(last, limits=dict(retained, node_revisions={})), 5)
        fourth, _ = publication_fixture(conn, left, 4, 2, 'next', 46, 6, 'Disabled',
                                        dict(retained, node_revisions={}))
        check_history(conn)
        _original_pins(conn, meta, org_slug=ORG, definition_id=fourth['definition_id'],
                       settings_id=fourth['settings_id'], budget=_ReadBudget())
    # Retirement is an old immutable operation, never a fresh target write.
    command = retire(new)
    receipt = dict(new, format='org-workflow-receipt@1', principal='founder', action='retire',
                   operation_key=command['operation_key'], submitted_revision=command['submitted_revision'],
                   target=right, base_version=2, request_digest=digest(encoded(command)), settings_id=None, generation=None)
    for field in ('admission', 'publication_revision', 'provenance'):
        del receipt[field]
    with conn:
        conn.execute('INSERT INTO workflow_seq_author_operations VALUES (?,?,?,?,?,?,?,?)',
            (ORG, 'founder', command['operation_key'], 'retire', command['submitted_revision'],
             receipt['request_digest'], encoded(receipt), digest(encoded(receipt))))
        conn.execute('INSERT INTO workflow_seq_retirements VALUES (?,?,?,?,?,?,?)',
            (ORG, 'founder', command['operation_key'], right, 2, new['definition_id'], new['definition_digest']))
    assert publish(f, command) == receipt
    with ns['s5reopen'](f) as reader:
        check_history(reader)
        refused(lambda: _pins(reader, meta, org_slug=ORG, definition_id=new['definition_id'],
                              settings_id=new['settings_id'], budget=_ReadBudget()), 'retired')
        _original_pins(reader, meta, org_slug=ORG, definition_id=new['definition_id'],
                       settings_id=new['settings_id'], budget=_ReadBudget())
        assert _read(reader, ORG, _ReadBudget(), 'operation', created['operation_key']) == created
    print('PASS mixed publication 1/2/1 and 2/2, original pins, creator, reverse settings and receipt corruption')


def read_pair(old: str, target: str, first: int) -> None:
    """Cold process, then alternating connections without clearing any cache."""
    from runtime.workflows.coding_authority_history import _Budget
    from runtime.workflows.sequential_author_views import _read
    from runtime.workflows.sequential_history import _sql_budget

    histories = []
    for attempt, variant in enumerate((first, 3-first, first, 3-first)):
        path = (old, target)[variant-1]
        with closing(sqlite3.connect(Path(path).as_uri()+'?mode=ro', uri=True)) as conn:
            conn.execute('PRAGMA query_only=ON')
            conn.execute('BEGIN')
            start = time.monotonic()
            deadline = start + 5
            budgets = tuple(_ReadBudget(deadline=deadline, sql_limit=limit)
                            for limit in (2000000, 2000000, 2000000, 32000000))
            retained = _Budget()
            history = read_sequential_history(conn, expected_org_slug=ORG, deadline=deadline,
                                              _budgets=budgets, retained_budget=retained)
            assert history.layout.authoring == variant and history.retained is not None
            complete = time.monotonic()-start
            selected = _ReadBudget()
            with _sql_budget(conn, selected):
                meta = _selected_layout(conn, selected)
            assert ('publication_revision' in {c[1] for c in meta['workflow_seq_author_versions']}) == (variant == 2)
            start = time.monotonic()
            listing = _ReadBudget()
            with _sql_budget(conn, listing):
                page = _read(conn, ORG, listing, 'list', '')
            histories.append((history.definition_ids, history.run_ids, page))
            assert histories[-1] == histories[0]
            print('author costs pending/order/attempt/variant', history.layout.pending, first, attempt, variant,
                  'complete/list seconds', round(complete, 4), round(time.monotonic()-start, 4),
                  'work/bytes/rows/sql observed,reference,data,legacy,retained,selected,list',
                  [(m.traversed, m.consumed, m.accepted_rows, getattr(m, 'sql_steps', None))
                   for m in (*budgets, retained, selected, listing)])


def compare_layouts(conn: sqlite3.Connection) -> None:
    import subprocess
    import sys

    with _copy(conn) as (root, _, old):
        if not read_sequential_layout(conn).pending:
            # Synthetic ordinary history on a private copy. No workflow row
            # shortcuts and no claim that this models full run pressure.
            when = '2026-12-01T00:00:00+00:00'
            with closing(sqlite3.connect(old)) as seed, seed:
                seed.execute('PRAGMA foreign_keys=ON')
                seed.executemany('INSERT INTO tasks(id,status,assigned_agent,team,brief,created_at,updated_at) '
                    'VALUES (?,?,?,?,?,?,?)', ((f'ordinary-{i}', 'completed', 's3_author', 'engineering',
                    'Synthetic ordinary task', when, when) for i in range(23000)))
                seed.executemany("INSERT INTO workflow_task_ownership(task_id,org_slug,version,kind,owner_id) "
                    "VALUES (?,?,1,'legacy',NULL)", ((f'ordinary-{i}', ORG) for i in range(23000)))
                seed.executemany('INSERT INTO task_results(task_id,agent,session_id,status,created_at) '
                    'VALUES (?,?,?,?,?)', ((f'ordinary-{i%23000}', 's3_author', f'private-{i}', 'completed', when)
                    for i in range(43000)))
            print('classic cost fixture added 23000 tasks and 43000 results')
        target = root / 'target.db'
        shutil.copyfile(old, target)
        with closing(sqlite3.connect(target)) as copy:
            copy.execute('PRAGMA foreign_keys=ON')
            with copy:
                copy.execute('BEGIN')
                target_fixture(copy)
        for first in (1, 2):
            subprocess.run([sys.executable, '-B', '-c',
                'import sys; from scripts.workflow_authoring_cases import read_pair; '
                'read_pair(sys.argv[1], sys.argv[2], int(sys.argv[3]))',
                str(old), str(target), str(first)], check=True)


def dual_layout(ns: dict, f: Any) -> None:
    conn = f.conn
    first = publish(f, save())
    before = check_history(conn).layout
    compare_layouts(conn)
    for damaged in (TARGET.replace('publication_revision INTEGER NOT NULL', 'publication_revision INTEGER'),
                    TARGET.replace(REVISION, REVISION[:-1]+' DEFAULT 1,'),
                    TARGET.replace(' OR publication_revision=2', '')):
        with rollback_damage(conn):
            target_fixture(conn, damaged)
            refused(lambda: check_history(conn))
            refused(lambda: _selected_layout(conn, _ReadBudget()))
    with conn:
        target_fixture(conn)
    with ns['s5reopen'](f) as reopened:
        target = check_history(reopened).layout
        assert target != before and target.authoring and target.pending == before.pending
        assert read_sequential_history(reopened, expected_org_slug=ORG, startup=True).layout == target
        assert _selected_layout(reopened, _ReadBudget())['workflow_seq_author_versions'][-1][1] == 'publication_revision'
    assert publish(f, save()) == first
    original = snapshot(conn)
    refused(lambda: publish(f, save(31)), 'author_target_read_only')
    refused(lambda: publish(f, save(32, first)), 'author_target_read_only')
    refused(lambda: publish(f, dict(save(33), format='org-workflow-save@2')))
    assert snapshot(conn) == original
    for sql in ('DROP INDEX workflow_seq_author_head', 'DROP TRIGGER workflow_seq_author_versions_no_update',
                'CREATE TEMP TABLE workflow_seq_author_versions(dummy)'):
        with rollback_damage(conn):
            conn.execute(sql)
            refused(lambda: check_history(conn))
            refused(lambda: _selected_layout(conn, _ReadBudget()))
    print('PASS dual author layout and replay', target.pending)
    mixed_history(ns, f)


def layouts(ns, f):
    from runtime.workflows.sequential_history import prepare_layout_references
    prepare_layout_references()
    conn = f.conn
    layout = read_sequential_layout(conn)
    assert layout.authoring and layout.pending and layout.ownership == 2, 'I1a missing fresh authoring'
    assert set(AUTHOR_TABLES) <= _selected_layout(conn, _ReadBudget()).keys()
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / 'absent.db'
        db = Database(path)
        initialize_complete_org_schema(db, expected_org_slug=ORG, layout='J')
        db.close()
        with closing(sqlite3.connect(path)) as absent:
            assert not read_sequential_layout(absent).sequential
    for installer in (_classic_fixture, historical):
        with patch.dict(ns, initialize_fresh_org_database=installer), ns['s5fixture']() as old:
            ns['s7legacy'](old)
            with ns['s5reopen'](old) as reopened:
                assert {r[0] for r in reopened.execute('SELECT engine_version FROM workflow_seq_runs')} == {1, 2}
                prior = check_history(reopened).layout
                assert prior.pending == (installer is historical) and not prior.authoring
                assert set(ns['EXPECTED_REGISTERED_DEFINITIONS']) <= {tuple(row) for row in reopened.execute(
                    'SELECT identity,version,source_digest,definition_digest FROM workflow_seq_definitions')}
                assert not reopened.execute("SELECT 1 FROM sqlite_schema WHERE name GLOB 'workflow_seq_*_no_replace'").fetchone()
                refused(lambda: publish(old, save()), 'migration_required')
            if installer is _classic_fixture:
                with old.db.workflow_schema_transaction() as classic:
                    _execute_ddl(classic, AUTHOR_DDL)
                classic_layout(old.conn)
            else:
                with old.db.workflow_schema_transaction() as pending:
                    _execute_ddl(pending, AUTHOR_DDL)
            dual_layout(ns, old)
    print('PASS I1a fresh, absent, classic and pre-author pending')
    for statements in (
            ['DROP TABLE workflow_seq_retirements'], ['DROP TRIGGER workflow_seq_definitions_no_replace'],
            ['DROP INDEX workflow_seq_author_head'],
            ['CREATE TEMP TABLE workflow_seq_author_operations(dummy)'],
            ['ALTER TABLE workflow_seq_author_versions ADD COLUMN invalid TEXT'],
            [f'DROP TABLE {table}' for table in reversed(AUTHOR_TABLES)]):
        with rollback_damage(conn):
            for sql in statements:
                conn.execute(sql)
            before = snapshot(conn)
            for call in (lambda: read_sequential_layout(conn), lambda: check_history(conn),
                         lambda: _selected_layout(conn, _ReadBudget())):
                refused(call)
            assert snapshot(conn) == before
    # With *only* a Coding retirement, complete loss of the companion
    # and both definitions guards is indistinguishable from old pending.
    coding = next(item for item in preset_catalog() if item.pin.version == 3)
    tombstone = retire(coding.pin.model_dump())
    result = publish(f, tombstone)
    assert publish(f, tombstone) == result
    with rollback_damage(conn):
        restore = conn.execute("SELECT sql FROM sqlite_schema WHERE name='workflow_seq_retirements_no_delete'").fetchone()[0]
        conn.execute('DROP TRIGGER workflow_seq_retirements_no_delete')
        conn.execute('DELETE FROM workflow_seq_retirements')
        conn.execute(restore)
        refused(lambda: check_history(conn), 'author_link_conflict')
    with rollback_damage(conn):
        for table in reversed(AUTHOR_TABLES):
            conn.execute(f'DROP TABLE {table}')
        for guard in ('no_replace', 'no_sentinel'):
            conn.execute(f'DROP TRIGGER workflow_seq_definitions_{guard}')
        assert not check_history(conn).layout.authoring
    print('PASS I2b partial, altered and shadow layouts refused, total-loss boundary demonstrated')


def classic_layout(conn: sqlite3.Connection) -> None:
    layout = read_sequential_layout(conn)
    assert layout.sequential and layout.schema_version == layout.ownership == 2 and layout.coding
    assert layout.authoring and not layout.pending
    assert check_history(conn).layout == layout
    assert set(AUTHOR_TABLES) <= _selected_layout(conn, _ReadBudget()).keys()
    for sql in ('DROP TABLE workflow_seq_retirements',
                'CREATE INDEX workflow_seq_extra ON workflow_seq_definitions(version)',
                'CREATE TABLE workflow_seq_pending(dummy)'):
        with rollback_damage(conn):
            conn.execute(sql)
            before = snapshot(conn)
            refused(lambda: read_sequential_layout(conn), 'workflow_seq_complete_layout_mismatch')
            refused(lambda: check_history(conn), 'workflow_seq_complete_layout_mismatch')
            refused(lambda: _selected_layout(conn, _ReadBudget()), 'selected_layout_mismatch')
            assert snapshot(conn) == before
    print('PASS classic authoring exact layout, missing table, extra index and pending residue')


def registration(ns):
    from scripts import setup_sequential_coding as setup

    coding = setup.read_generic_coding_release()

    def inspect():
        return setup._inspect(conn, org=ORG, action='register', command=None, key=None,
                              compiled=coding, budget=_ReadBudget())

    def append():
        conn.set_authorizer(setup._insert_only('register'))
        try:
            return setup._write(conn, ORG, 'register', None, selected)
        finally:
            conn.set_authorizer(None)

    for installer in (historical, ns['initialize_fresh_org_database']):
        with tempfile.TemporaryDirectory() as directory, closing(
                installer(Path(directory) / 'org.db', expected_org_slug=ORG)) as db:
            with db.workflow_schema_transaction() as conn:
                selected = inspect()
                assert not selected['registered'] and selected['write'] is not None
                for field, value, error in (
                        ('source_digest', 'a'*64, 'definition_conflict'),
                        ('validator_pin', 'other', 'definition_pin_conflict')):
                    with rollback_damage(conn):
                        row = dict(selected['write'], **{field: value})
                        conn.execute('INSERT INTO workflow_seq_definitions VALUES(?,?,?,?,?,?,?,?,?,?)',
                                     tuple(row.values()))
                        changes = conn.total_changes
                        refused(inspect, error)
                        assert conn.total_changes == changes
                with rollback_damage(conn):
                    # Challenge the write filter directly even with a trusted trigger name.
                    conn.execute('DROP TRIGGER IF EXISTS workflow_seq_definitions_no_replace')
                    conn.execute('CREATE TRIGGER workflow_seq_definitions_no_replace BEFORE INSERT '
                                 'ON workflow_seq_definitions BEGIN INSERT INTO workflow_seq_definitions '
                                 'SELECT * FROM workflow_seq_definitions; END')
                    refused(append, 'not authorized')
                before = setup._inventory(conn, time.monotonic()+10)
                changes = conn.total_changes
                inserted = append()
                assert conn.total_changes == changes + 1
                setup._preserved(before, setup._inventory(conn, time.monotonic()+10), inserted)
            with db.workflow_schema_transaction() as conn:
                changes = conn.total_changes
                repeat = inspect()
                assert repeat['registered'] and repeat['write'] is None and conn.total_changes == changes
                assert conn.execute('SELECT definition_bytes FROM workflow_seq_definitions').fetchone()[0] == coding.raw
            print('PASS offline register', installer.__name__, 'conflicts, trigger write denial, append and repeat')


@contextmanager
def _copy(conn: sqlite3.Connection) -> Iterator[tuple[Path, Path, Path]]:
    with tempfile.TemporaryDirectory(prefix='pending-migration-', dir=os.environ.get('TMPDIR')) as temporary:
        root = Path(temporary).resolve()
        home = root / 'daemon-home'
        home.mkdir()
        (root / 'happyranch.yaml').write_text('schema_version: 2\ntype: multi-org-runtime\n')
        org = root / 'orgs' / 'scratch' / 'org'
        org.mkdir(parents=True)
        (org / 'teams.yaml').write_text('teams: []\n')
        (home / 'runtimes.yaml').write_text(json.dumps(dict(active=str(root), registered=[str(root)])))
        path = org.parent / 'happyranch.db'
        with sqlite3.connect(path) as target:
            conn.backup(target)
            target.execute('PRAGMA journal_mode=DELETE')
        with patch.dict(os.environ, HAPPYRANCH_DAEMON_HOME=str(home)):
            yield root, home, path


def _files(root: Path) -> dict:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob('*') if p.is_file()}


def _snapshot(ns: dict[str, Any], path: Path) -> tuple:
    with sqlite3.connect(path) as conn:
        return ns['storage_snapshot'](conn)


def prepare_frozen_authoring(conn: sqlite3.Connection) -> None:
    """Only on the disposable copy of a digest-checked synthetic backup."""
    schema = conn.execute("""SELECT name,sql FROM sqlite_schema WHERE tbl_name IN (
        'workflow_seq_author_operations','workflow_seq_author_versions','workflow_seq_retirements')
        OR name IN ('workflow_seq_definitions_no_replace','workflow_seq_definitions_no_sentinel')
        ORDER BY name""").fetchall()
    if not schema:  # Original assignment exports predate authoring.
        return
    if sha256(_bytes(schema)).hexdigest() == '0e0c89ad5543e54479738f2b172f1145cfbc7feb7a834e90b277de1409443a5f':
        assert read_sequential_layout(conn).authoring  # PR4 capture, already current
        return
    assert sha256(_bytes(schema)).hexdigest() == 'bd3d0a20cc96150829968bce8de7ac26f40bbf21169571772483d7a374f64f00'
    refused(lambda: read_sequential_layout(conn), 'workflow_seq_complete_layout_mismatch')
    for table in AUTHOR_TABLES:
        assert not conn.execute(f'SELECT 1 FROM {table} LIMIT 1').fetchone()
    with conn:
        conn.execute('BEGIN')
        for table in reversed(AUTHOR_TABLES):
            conn.execute(f'DROP TABLE {table}')
        conn.execute('DROP TRIGGER workflow_seq_definitions_no_replace')
        conn.execute('DROP TRIGGER workflow_seq_definitions_no_sentinel')
        _execute_ddl(conn, AUTHOR_DDL)
    assert read_sequential_layout(conn).authoring
    print('PASS frozen empty authoring DDL refused, current fixture accepted')


def migration_rowids(ns):
    from scripts.migrate_workflow_authoring import migrate

    import base64
    from scripts.workflow_pin_history_cases import fixtures, proof
    coding = next(item for item in preset_catalog() if item.pin.identity == ns['CODING'] and item.pin.version == 3)
    # Seed only historical rows. The v3 insert below must allocate its own rowid.
    queued = fixtures()['queued']
    raw = base64.b64decode(queued['db'])
    assert sha256(raw).hexdigest() == queued['digest']
    with ns['s3_fixture'](released=True, snapshot=raw) as prior:
        def retained(identity, version):
            row, = prior.conn.execute('SELECT * FROM workflow_seq_definitions WHERE identity=? AND version=?',
                                      (identity, version))
            return dict(row)
        v2 = retained(ns['CODING'], 2)
        assert v2['definition_digest'] == ns['EXPECTED_REGISTERED_DEFINITIONS'][0][-1]
        draft = retained(ns['DR_IDENTITY'], 1)
        proof(ns, draft)
    with tempfile.TemporaryDirectory() as directory, closing(
            historical(Path(directory) / 'pending.db', expected_org_slug=ORG)) as db:
        for rowids, expected in (((-2,), None), ((-20, -8), None), ((-1, 3), None),
                                 ((-2, 4), 5), ((), 1), ((7,), 8), ((0,), 1)):
            with _copy(db._conn) as (root, _, path):
                with closing(sqlite3.connect(path)) as conn:
                    for rowid, row in zip(rowids, (v2, draft)):
                        conn.execute('INSERT INTO workflow_seq_definitions(rowid,' + ','.join(row)
                                     + ') VALUES(?,?,?,?,?,?,?,?,?,?,?)', (rowid, *row.values()))
                    conn.commit()
                backup = root / 'backup.db'
                shutil.copyfile(path, backup)
                files = _files(root)
                options = dict(apply=True, confirm_cooperative_offline=True, backup=backup)
                if expected is None:
                    refused(lambda: migrate(root, ORG), 'sentinel')
                    refused(lambda: migrate(root, ORG, **options), 'sentinel')
                    assert files == _files(root), rowids
                else:
                    assert migrate(root, ORG)['action'] == 'migration_required' and files == _files(root)
                    assert migrate(root, ORG, **options)['changed']
                    with closing(sqlite3.connect(path)) as conn:
                        row, exists = inspect_definition(conn, coding, _ReadBudget())
                        assert not exists
                        cursor = conn.execute('INSERT INTO workflow_seq_definitions VALUES(?,?,?,?,?,?,?,?,?,?)',
                                              tuple(row.values()))
                        assert cursor.lastrowid == expected and check_history(conn).layout.authoring
                print('PASS migration rowids', rowids, 'next', expected)


def migration(ns):
    from scripts import migrate_workflow_authoring as migrate
    with patch.dict(ns, initialize_fresh_org_database=_classic_fixture):
        # Historical F with just the two Coding pins, and classic J with admitted runs.
        for fixture in (ns['s3_fixture'](released=True, layout='F'), ns['s5fixture']()):
            with fixture as old:
                old.db.insert_audit_log(old.source.id, old.source.assigned_agent, 'classic_fixture', {'preserve': True})
                with _copy(old.conn) as (root, home, path):
                    classic_migration(ns, root, home, path)
    with patch.dict(ns, initialize_fresh_org_database=historical), ns['s5fixture']() as old:
        ns['s7legacy'](old)
        with _copy(old.conn) as (ambiguous, _, source):
            with closing(sqlite3.connect(source)) as damaged:
                damaged.execute('DROP TRIGGER workflow_seq_definitions_no_update')
                damaged.execute('UPDATE workflow_seq_definitions SET rowid=-1 WHERE version=3')
                damaged.execute(old.conn.execute("SELECT sql FROM sqlite_schema WHERE "
                                "name='workflow_seq_definitions_no_update'").fetchone()[0])
                damaged.commit()
            original_files = _files(ambiguous)
            refused(lambda: migrate.migrate(ambiguous, ORG), 'sentinel')
            assert _files(ambiguous) == original_files
        with _copy(old.conn) as (normal, _, original):
            backup = normal / 'backup.db'
            shutil.copyfile(original, backup)
            before = _snapshot(ns, original)
            assert migrate.migrate(normal, ORG, apply=True, confirm_cooperative_offline=True,
                                   backup=backup)['changed']
            after = _snapshot(ns, original)
            assert all(after[1][k] == v for k, v in before[1].items())
        with _copy(old.conn) as (root, _, path):
            migration_faults(ns, old, root, path, migrate)


def classic_migration(ns: dict, root: Path, home: Path, path: Path) -> None:
    from scripts.migrate_workflow_authoring import migrate

    backup = root / 'backup.db'
    shutil.copyfile(path, backup)
    options = dict(apply=True, confirm_cooperative_offline=True, backup=backup)
    schema, rows = _snapshot(ns, path)
    with closing(sqlite3.connect(path)) as conn:
        layout = read_sequential_layout(conn)
    assert layout.coding and not layout.pending and not layout.authoring
    if layout.document == 'F':
        assert rows['workflow_seq_definitions'][0] == 2
    else:
        assert layout.document == 'J' and rows['workflow_seq_runs'][0] > 0
    assert rows['audit_log'][0] > 0
    assert 'workflow_seq_pending' not in rows and not set(AUTHOR_TABLES).intersection(rows)
    files = _files(root)
    assert migrate(root, ORG)['action'] == 'migration_required'
    (home / 'daemon.port').write_text('43210')
    refused(lambda: migrate(root, ORG, **options), 'daemon_offline_port_present')
    (home / 'daemon.port').unlink()
    refused(lambda: migrate(root, ORG, apply=True, confirm_cooperative_offline=True), 'backup_required')
    assert _files(root) == files
    assert migrate(root, ORG, **options) == dict(org=ORG, action='migrated', changed=True)
    installed, current = _snapshot(ns, path)
    assert set(schema) <= set(installed)
    assert current.keys() - rows.keys() == set(AUTHOR_TABLES)
    assert all(current[table] == (0, ()) for table in AUTHOR_TABLES)
    added = set(installed) - set(schema)
    assert {name for kind, name, _, sql in added if kind == 'index' and sql} == {'workflow_seq_author_head'}
    assert {name for _, name, table, _ in added if table not in AUTHOR_TABLES} == {
        'workflow_seq_definitions_no_replace', 'workflow_seq_definitions_no_sentinel'}

    def digests(data: dict) -> dict:
        return {name: sha256(repr(data[name]).encode()).hexdigest() for name in sorted(rows)}

    before, after = digests(rows), digests(current)
    assert before == after and all(current[name] == rows[name] for name in rows)
    for stage, values in (('before', before), ('after', after)):
        print('classic', layout.document, stage, len(values), 'table digests SHA256', sha256(_bytes(values)).hexdigest(),
              'audit_log', values['audit_log'])
    files = _files(root)
    for args in ({}, options):
        assert migrate(root, ORG, **args) == dict(org=ORG, action='verified', changed=False)
        assert _files(root) == files
    with closing(sqlite3.connect(path)) as conn:
        target = check_history(conn).layout
        assert target.authoring and not target.pending and target.document == layout.document
        with conn:
            target_fixture(conn)
    files = _files(root)
    for args in ({}, options):
        refused(lambda: migrate(root, ORG, **args), 'target_unsupported')
        assert _files(root) == files
    with closing(sqlite3.connect(path)) as conn:
        conn.execute('DROP INDEX workflow_seq_author_head')
    files = _files(root)
    refused(lambda: migrate(root, ORG, **options), 'workflow_seq_complete_layout_mismatch')
    assert _files(root) == files
    print('PASS classic migration, verify, byte-identical reapply and damaged target refusal')


def migration_faults(ns, old, root, path, migrate):
    backup = root / 'backup.db'
    shutil.copyfile(path, backup)
    before, files = _snapshot(ns, path), _files(root)
    def apply():
        return migrate.migrate(root, ORG, apply=True, confirm_cooperative_offline=True, backup=backup)
    assert migrate.migrate(root, ORG)['action'] == 'migration_required'
    assert files == _files(root), 'I1b check wrote files'
    refused(lambda: migrate.migrate(root, 'foreign'))
    refused(lambda: migrate.migrate(root, ORG, apply=True, confirm_cooperative_offline=True), 'backup_required')
    dirty = Path(str(path) + '-wal')
    dirty.write_bytes(b'dirty')
    refused(apply, 'checkpoint_required')
    dirty.unlink()
    # org_access deliberately retains a failed owner's fence. Use a
    # separate stopped copy per injected failure.
    with _copy(old.conn) as (busy_root, _, busy_path), closing(sqlite3.connect(busy_path)) as busy:
        busy_backup = busy_root / 'backup.db'
        shutil.copyfile(busy_path, busy_backup)
        busy.execute('BEGIN IMMEDIATE')
        refused(lambda: migrate.migrate(busy_root, ORG, apply=True, confirm_cooperative_offline=True,
                                        backup=busy_backup), 'locked')
    def interrupted(conn, ddl):
        _execute_ddl(conn, ddl.split('CREATE INDEX')[0])
        raise ValueError('mid-DDL')
    with _copy(old.conn) as (fault_root, _, fault_path), patch.object(migrate, '_execute_ddl', interrupted):
        fault_backup = fault_root / 'backup.db'
        shutil.copyfile(fault_path, fault_backup)
        refused(lambda: migrate.migrate(fault_root, ORG, apply=True, confirm_cooperative_offline=True,
                                        backup=fault_backup), 'mid-DDL')
        assert before == _snapshot(ns, fault_path), 'I1b failed transaction leaked DDL'
    real = sqlite3.connect
    class LostAck(sqlite3.Connection):
        def commit(self):
            super().commit()
            raise sqlite3.OperationalError('lost ack')
    def connect(name, *args, **kwargs):
        if 'mode=rw' in str(name):
            kwargs['factory'] = LostAck
        return real(name, *args, **kwargs)
    with patch.object(sqlite3, 'connect', connect):
        refused(apply, 'commit_uncertain')
    assert migrate.migrate(root, ORG)['action'] == 'verified'
    files = _files(root)
    assert not apply()['changed'] and files == _files(root), 'I1b reapply wrote files'
    after = _snapshot(ns, path)
    assert set(before[0]) <= set(after[0]) and all(after[1][k] == v for k, v in before[1].items())
    with closing(sqlite3.connect(path)) as reopened:
        assert check_history(reopened).layout.authoring
    print('PASS I1b offline migration, stable rows, rollback, lost acknowledgment and zero-write reapply')


def pins(ns, f):
    conn = f.conn
    catalog = preset_catalog()
    assert sorted((c.pin.identity, c.pin.version, c.pin.source_digest, c.pin.definition_digest)
                  for c in catalog) == sorted(ns['EXPECTED_REGISTERED_DEFINITIONS'])
    for item in catalog:
        row, exists = inspect_definition(conn, item, _ReadBudget())
        assert exists and row['definition_bytes'] == item.raw
    coding = next(x for x in catalog if x.pin.version == 3)
    identity = 'org/scratch/' + 'a'*32
    refused(lambda: DefinitionPin.model_validate(dict(catalog[0].pin.model_dump(), identity=identity)))
    for invalid in (identity.upper(), identity.replace('/', '%2F'), identity+'\n'):
        refused(lambda: GenericDefinitionPin.model_validate(dict(coding.pin.model_dump(), identity=invalid)))
    before = snapshot(conn)
    for target in (identity.replace('scratch', 'other'), coding.pin.identity, identity.upper(), identity.replace('/', '%2F')):
        refused(lambda: publish(f, dict(save(), identity=target, base_version=1)), 'author_identity_invalid')
    refused(lambda: publish(f, dict(save(), document=dict(save()['document'], roles=[]))), 'invalid_document')
    refused(lambda: publish(f, dict(save(), definition_digest='a'*64)), 'author_request_invalid')
    assert snapshot(conn) == before
    with rollback_damage(conn):
        refused(lambda: owner.publish_uncommitted(conn, ORG, _bytes(save()), (identity, coding)), 'author_pin_conflict')
        assert snapshot(conn) == before
    print('PASS I3a @1, syntax, namespace, injection and compiler pin')
    def scoped():
        selected = read_setup_history(conn, expected_org_slug=ORG, catalog=True, deadline=time.monotonic()+5)
        assert selected is not None

    for mode in ('tuple', 'reserved-id', 'digest', 'link', 'alternate'):
        with ns['s3_fixture'](released=True) as damaged:
            conn = damaged.conn
            receipt = publish(damaged, save())
            canonical = conn.execute('SELECT id FROM workflow_seq_definitions WHERE version=3').fetchone()[0]
            conn.execute('BEGIN')
            triggers = list(conn.execute("SELECT name,sql FROM sqlite_schema WHERE type='trigger' AND "
                "tbl_name IN ('workflow_seq_definitions','workflow_seq_author_versions')"))
            for name, _ in triggers:
                conn.execute('DROP TRIGGER ' + name)
            if mode == 'tuple':
                raw = _bytes(dict(json.loads(coding.raw), description='Other'))
                conn.execute('UPDATE workflow_seq_definitions SET definition_bytes=?,definition_digest=?,'
                             'source_digest=? WHERE id=?', (raw, sha256(raw).hexdigest(),
                                                            sha256(raw+b'\n').hexdigest(), canonical))
            elif mode == 'link':
                conn.execute('UPDATE workflow_seq_author_versions SET definition_id=?', (canonical,))
            elif mode == 'digest':
                conn.execute('DELETE FROM workflow_seq_definitions WHERE id=?', (canonical,))
                conn.execute('UPDATE workflow_seq_definitions SET definition_digest=? WHERE id=?',
                             (coding.pin.definition_digest, receipt['definition_id']))
            else:
                conn.execute("UPDATE workflow_seq_definitions SET id='alternate' WHERE id=?", (canonical,))
                if mode == 'reserved-id':
                    conn.execute('PRAGMA defer_foreign_keys=ON')
                    conn.execute('UPDATE workflow_seq_definitions SET id=? WHERE id=?',
                                 (canonical, receipt['definition_id']))
                    for table in ('workflow_seq_author_versions', 'workflow_seq_settings'):
                        if table == 'workflow_seq_settings':
                            sql = conn.execute("SELECT sql FROM sqlite_schema WHERE name='workflow_seq_settings_no_update'").fetchone()[0]
                            conn.execute('DROP TRIGGER workflow_seq_settings_no_update')
                        conn.execute(f'UPDATE {table} SET definition_id=? WHERE definition_id=?',
                                     (canonical, receipt['definition_id']))
                    conn.execute(sql)
            for _, sql in triggers:
                conn.execute(sql)
            conn.commit()
            before = snapshot(conn)
            base = '/workflows/sequential/authoring/v1/workflows'
            selected_id = ('alternate' if mode == 'alternate' else receipt['definition_id']
                           if mode == 'digest' else canonical)
            for path in (base, base + '/' + selected_id, '/workflows/sequential/views/v2/definitions/' + selected_id):
                result = asyncio.run(ns['setup_request'](damaged, 'GET', path,
                                     expected=200 if mode == 'alternate' else 409))
                assert result.headers.get('cache-control') == 'no-store'
                if mode == 'alternate' and path == base + '/alternate':
                    preset = result.json()
                    assert preset['origin'] == 'release' and preset['definition_id'] == 'alternate'
                    assert preset['identity'] == 'release/happyranch/coding' and preset['version'] == 3
                    assert preset['actions'] == ['view', 'retire']
            if mode in ('digest', 'link', 'reserved-id'):
                asyncio.run(ns['setup_request'](damaged, 'GET',
                    '/workflows/sequential/views/v2/settings?definition_identity='+receipt['identity'], expected=409))
            registrar = SequentialBuiltinStore(damaged.org)
            def selected_read():
                with damaged.db.coherent_read_view():
                    scoped()
            if mode == 'alternate':
                check_history(conn)
                selected_read()
                row, exists = inspect_definition(conn, coding, _ReadBudget())
                assert exists and row['id'] == 'alternate'
                registrar.ensure_registered()
            else:
                for check in (lambda: check_history(conn), selected_read, registrar.ensure_registered, lambda: inspect_definition(conn, coding, _ReadBudget())):
                    refused(check)
            assert snapshot(conn) == before
    print('PASS I3b tuple, reserved ID, digest, author link and alternate historical ID')


def author_list(ns: dict, f: Any, first: dict, *, classic: bool) -> None:
    from runtime.workflows import sequential_author_views as views

    def page(version, scans, *, damaged=False):
        with (patch.object(views, 'read_sequential_history', wraps=read_sequential_history) as full,
              patch.object(views, 'read_setup_history', wraps=read_setup_history) as scoped):
            response = asyncio.run(ns['setup_request'](f, 'GET', '/workflows/sequential/authoring/v1/workflows',
                expected=409 if damaged else 200, code='sequential_history_unverified' if damaged else None))
        assert full.call_count == scans, ('full history reads per list', full.call_count, scans)
        if damaged:
            return
        rows = response.json()['workflows']
        assert sorted((row['identity'], row['version']) for row in rows) == [
            (first['identity'], version), (ns['CODING'], 3)]
        if not classic:
            assert any(call.kwargs.get('catalog') for call in scoped.call_args_list)
            checked = set().union(*(call.kwargs['definition_ids'] for call in scoped.call_args_list
                                    if not call.kwargs.get('catalog') and call.kwargs.get('include_current', True)))
            assert checked == {row['definition_id'] for row in rows}

    page(1, int(classic))
    if not classic:
        return
    page(1, 0)
    command = save(2, first)
    publish(f, command)
    page(2, 1)
    page(2, 0)

    # A native edit on the shared connection, without touching workflow rows.
    conn = f.conn
    with rollback_damage(conn):
        page(2, 1)  # Even an unchanged joined transaction must check afresh.
    task, agent = conn.execute('SELECT task_id,principal FROM workflow_seq_visits LIMIT 1').fetchone()
    change_agent = 'UPDATE tasks SET assigned_agent=? WHERE id=?'
    with conn:
        assert conn.execute(change_agent, ('wrong-agent', task)).rowcount == 1
    page(2, 1, damaged=True)
    # A successful read of an uncommitted repair must not survive rollback.
    with rollback_damage(conn):
        conn.execute(change_agent, (agent, task))
        page(2, 1)
    page(2, 1, damaged=True)
    with conn:
        conn.execute(change_agent, (agent, task))
    page(2, 1)

    # An unrelated native result reaches the retained discriminator alone.
    # Neither its in-place edit nor its repair increments conn.total_changes.
    with closing(sqlite3.connect(f.db.path)) as other:
        with other:
            result = other.execute("INSERT INTO task_results(task_id,agent,session_id,status,created_at) "
                "VALUES ('s5-parent','s3_manager','extra','completed',?)", (f.source.created_at.isoformat(),)).lastrowid
        page(2, 1)
        page(2, 0)
        for value, damaged in [('{"nested":{"action":"coding_bad","action":"ok"}}', True), (None, False)]:
            with other:
                assert other.execute('UPDATE task_results SET decision_json=? WHERE id=?', (value, result)).rowcount == 1
            page(2, 1, damaged=damaged)

    # Restore literal guards before every GET. A damaged v2 receipt is not
    # the v1 creator receipt that the list independently projects.
    def damage(trigger, sql, args=()):
        ddl = conn.execute('SELECT sql FROM sqlite_schema WHERE name=?', (trigger,)).fetchone()[0]
        with conn:
            conn.execute('BEGIN')
            conn.execute('DROP TRIGGER ' + trigger)
            assert conn.execute(sql, args).rowcount > 0
            conn.execute(ddl)

    update = 'UPDATE workflow_seq_author_operations SET receipt_digest=? WHERE operation_key=?'
    key = command['operation_key']
    digest = conn.execute('SELECT receipt_digest FROM workflow_seq_author_operations WHERE operation_key=?',
                          (key,)).fetchone()[0]
    for value, damaged in [('0' * 64, True), (digest, False)]:
        damage('workflow_seq_author_operations_no_update', update, (value, key))
        page(2, 1, damaged=damaged)
    damage('workflow_seq_outbox_no_delete', 'DELETE FROM workflow_seq_outbox')
    page(2, 1, damaged=True)
    page(2, 1, damaged=True)


def target_pages(ns: dict, f: Any) -> None:
    from runtime.workflows import sequential_author_views as views

    heads = sorted((publish(f, save(70+i)) for i in range(5)), key=lambda r: r['identity'])

    def pages(retired: bool) -> None:
        after, observed = '', []
        for index in range(3):
            with ns['s5reopen'](f) as reader:
                page = views._read(reader, ORG, _ReadBudget(), 'list', after)
            custom = [row['identity'] for row in page['workflows'] if row['origin'] == 'org']
            assert any(row['origin'] == 'release' for row in page['workflows']) == (index == 0)
            if retired and index == 1:
                assert not custom
            observed.extend(custom)
            after = page['next_after']
            assert after == (heads[index*2+1]['identity'] if index < 2 else None)
        assert observed == [row['identity'] for i, row in enumerate(heads) if not retired or i not in (2, 3)]

    pages(False)
    for index in (2, 3):
        publish(f, retire(heads[index], 80+index))
    pages(True)
    with f.conn:
        target_fixture(f.conn)
    pages(True)
    for index in (2, 3):
        with ns['s5reopen'](f) as reader:
            assert views._read(reader, ORG, _ReadBudget(), 'operation', heads[index]['operation_key']) == heads[index]
    print('PASS revisioned author list across empty retired page and original lookup')


def routes(ns, f):
    with ns['s5fixture']() as other:
        target_pages(ns, other)
    first = publish(f, save())
    before = snapshot(f.conn)
    base = '/workflows/sequential/authoring/v1/'
    author_list(ns, f, first, classic=False)
    for layout in ('F', 'J'):
        with patch.dict(ns, initialize_fresh_org_database=_classic_fixture), ns['s5fixture'](layout=layout) as old:
            with old.db.workflow_schema_transaction() as conn:
                _execute_ddl(conn, AUTHOR_DDL)
            assert read_sequential_layout(old.conn).document == layout
            author_list(ns, old, publish(old, save()), classic=True)
            print('PASS classic list', layout, 'warm, append, native task/result, author receipt, truncated outbox')
    for proof in ({}, {'authorization': 'Bearer synthetic-invalid'}, {'authorization': 'Bearer hrreg_synthetic'},
                  {'x-session-id': 'only-a-task'}):
        denied = asyncio.run(ns['setup_request'](f, 'PUT', base + 'retire', body=retire(first),
                                                expected=401, headers=proof))
        assert denied.headers.get('cache-control') == 'no-store'
        response = asyncio.run(ns['setup_request'](f, 'PUT', base + 'save', body=save(2, first),
                                                  expected=401, headers=proof))
        assert response.headers.get('cache-control') == 'no-store', (response.headers.get('cache-control'), response.status_code)
    asyncio.run(ns['setup_request'](f, 'GET', '/workflows/sequential/views/v2/definitions'))
    from runtime.daemon.app import create_app
    from runtime.daemon.state import DaemonState
    state = DaemonState(runtime=ns['RuntimeDir'](f.root.parent.parent), settings=ns['Settings']())
    try:
        paths = create_app(state).openapi()['paths']
        assert {path.split(base)[1] for path in paths if base in path} == {
            'agent/create', 'retire', 'save', 'operations', 'workflows', 'workflows/{definition_id}'}, 'S1b wrong author route set'
    finally:
        state.metrics_store.close()
        state.direct_connect_authority_store.close()
    assert snapshot(f.conn) == before
    print('PASS S1b/S1c founder-only save and retirement, exact OpenAPI paths')
