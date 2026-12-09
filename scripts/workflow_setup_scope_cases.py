"""Setup scope/cost observations in the existing private schema-load venue."""
from __future__ import annotations

import asyncio
import json
import sqlite3
from contextlib import nullcontext
from unittest.mock import patch
from typing import Any

from scripts.workflow_run_baseline import _batch, _measure, _seed, _source
from scripts.workflow_run_write_cases import _damage


def _command(f: Any, key: str, generation: int) -> dict:
    return dict(format='workflow-sequential-settings-put@2', operation_key=key,
        expected_generation=generation, definition=f.compiled.pin.model_dump(mode='json'),
        limits=f.compiled.definition.limits.model_dump(mode='json', exclude_unset=True))


def _flat(rows: list[dict]) -> None:
    for operation in sorted({row['operation'] for row in rows}):
        group = [row for row in rows if row['operation'] == operation]
        assert all(row['status'] == 'returned' for row in group), group
        for counter in ('consumed', 'traversed', 'accepted_rows', 'sql_steps'):
            values = [row['totals'][counter] for row in group]
            # Cold prepared statements make the production 1000-op progress
            # counters comparable; every counter must be exactly flat.
            assert len(set(values)) == 1, (operation, counter, values)


def setup_scope_cases(ns: dict[str, Any], case: str) -> None:
    # Existing acceptance venue isolation: compile the same SQL on each input,
    # rather than measuring different prepared-statement warmth after seeding.
    connect = sqlite3.connect
    def uncached(*args: Any, **kwargs: Any) -> Any:
        return connect(*args, **dict(kwargs, cached_statements=0))
    with patch.object(sqlite3, 'connect', side_effect=uncached):
        _setup_scope_cases(ns, case)


def _setup_scope_cases(ns: dict[str, Any], case: str) -> None:
    put, request = ns['setup_put'], ns['setup_request']
    if case in ('setup_cost', 'settings_cost', 'setup_history_cost', 'settings_history_cost'):
        dimensions = (dict(finished_org_runs=(0, 1, 3), unrelated_ordinary_history=(0, 50, 500),
            unrelated_unfinished_runs=(0, 1, 3)) if 'history' in case else dict(settings_generations=(10, 30, 60)))
        for dimension, sizes in dimensions.items():
            rows = []
            for size in sizes:
                with ns['s5fixture'](admitted=False) as f:
                    if dimension == 'unrelated_unfinished_runs':
                        target = f.source
                        for index in range(size):
                            _source(f, 'setup-unrelated-%04d' % index)
                            _batch(ns, f, 'setup-unrelated-%04d' % index)
                        f.source = target
                    else:
                        _seed(ns, f, dimension, size)
                    generation = size if dimension == 'settings_generations' else 1
                    # Same receipt shape/width on every fixture; older receipt
                    # remains the replay target after a later generation.
                    original = _command(f, 'scope-original', generation)
                    saved = asyncio.run(put(f, original)).json()
                    generation += 1
                    prefix = '/workflows/sequential/views/v2/'
                    if case.startswith('setup_'):
                        calls = [('definitions', lambda: asyncio.run(request(f, 'GET', prefix+'definitions'))),
                            ('definition', lambda: asyncio.run(request(f, 'GET', prefix+'definitions/s3-definition'))),
                            ('current', lambda: _same(asyncio.run(request(f, 'GET', prefix+'settings?definition_identity='+f.compiled.pin.identity)).json(), saved['original']))]
                    else:
                        calls = [('save', lambda: asyncio.run(put(f, _command(f, 'scope-next', generation)))),
                            ('admission', lambda: asyncio.run(put(f, ns['setup_admission'](original, 'scope-disable', generation+1, 'Disabled')))),
                            ('replay', lambda: _same(asyncio.run(put(f, original)).json(), saved)),
                            ('recovery', lambda: _same(asyncio.run(request(f, 'GET', '/workflows/sequential/settings/v2/operations?operation_key=scope-original')).json(), saved))]
                    for operation, call in calls:
                        rows.append(_measure(dimension, size, operation, call))
            _flat(rows)
        print('PASS PR3', case, 'measured total meters flat', flush=True)
    elif case == 'settings_old_generation':
        with ns['s4fixture']() as f:
            original = _command(f, 'old-operation', 1)
            saved = asyncio.run(put(f, original)).json()
            asyncio.run(put(f, _command(f, 'current-operation', 2)))
            for identity in ('', 'release/absent'):
                asyncio.run(request(f, 'GET', '/workflows/sequential/views/v2/settings?definition_identity='+identity,
                    expected=404, code='sequential_settings_not_found'))
            _damage(f.conn, 'workflow_seq_settings',
                'UPDATE workflow_seq_settings SET snapshot_digest=? WHERE id=?', ('0'*64, 's3-settings'))
            # Untouched old damage belongs to audit, not a global hot-path veto.
            asyncio.run(request(f, 'GET', '/workflows/sequential/views/v2/settings?definition_identity='+f.compiled.pin.identity))
            assert asyncio.run(put(f, original)).json() == saved
            asyncio.run(put(f, _command(f, 'after-old-damage', 3)))
            before = tuple(f.conn.iterdump())
            asyncio.run(request(f, 'GET', '/workflows/sequential/settings/v2/operations?operation_key=s3-save',
                expected=409, code='sequential_history_unverified'))
            assert tuple(f.conn.iterdump()) == before
        print('PASS PR3 settings_old_generation untouched/own-pin boundaries', flush=True)
    elif case == 'settings_compatibility':
        from scripts.workflow_pending_layout_cases import _classic_fixture
        from runtime.workflows.sequential_builtin import SequentialBuiltinStore
        for kind in ('classic', 'engine1', 'retained'):
            creation = patch.dict(ns, {'initialize_fresh_org_database': _classic_fixture}) if kind == 'classic' else nullcontext()
            with creation, ns['s4fixture']() as f:
                original = _command(f, 'compat-original', 1)
                asyncio.run(put(f, original))
                catalog_pin = asyncio.run(put(f, ns['setup_command'](f, 'compat-catalog-old', 0))).json()['original']['id']
                asyncio.run(put(f, ns['setup_command'](f, 'compat-catalog-current', 1)))
                if kind == 'engine1':
                    ns['s7legacy'](f)
                elif kind == 'retained':
                    f.conn.execute('INSERT INTO workflow_coding_mappings VALUES (?,?,?,?,?,?,?,?,?,?)',
                        ('retained-mapping', 'scratch', 'release/happyranch/coding', 1, 'founder',
                         'retained-op', 'a'*64, b'{}', 'b'*64, '2026-12-03T00:00:00+00:00'))
                    f.conn.commit()
                _damage(f.conn, 'workflow_seq_settings',
                    'UPDATE workflow_seq_settings SET snapshot_digest=? WHERE id=?', ('0'*64, 's3-settings'))
                before = tuple(f.conn.iterdump())
                for path in ('/workflows/sequential/views/v2/definitions',
                        '/workflows/sequential/views/v2/settings?definition_identity='+f.compiled.pin.identity,
                        '/workflows/sequential/settings/v2/operations?operation_key=compat-original'):
                    asyncio.run(request(f, 'GET', path, expected=409, code='sequential_history_unverified'))
                asyncio.run(put(f, _command(f, 'compat-next', 2), expected=409, code='sequential_history_unverified'))
                assert tuple(f.conn.iterdump()) == before
                _damage(f.conn, 'workflow_seq_definitions',
                    'DELETE FROM workflow_seq_definitions WHERE identity=? AND version=2', ('release/happyranch/coding',))
                _damage(f.conn, 'workflow_seq_settings',
                    'UPDATE workflow_seq_settings SET snapshot_digest=? WHERE id=?', ('0'*64, catalog_pin))
                before = tuple(f.conn.iterdump())
                try:
                    SequentialBuiltinStore(f.org).ensure_registered()
                except ValueError as exc:
                    assert 'digest_invalid' in str(exc), str(exc)
                else:
                    raise AssertionError('compatibility registration ignored its old catalog pin')
                assert tuple(f.conn.iterdump()) == before
            print('PASS PR3 settings_compatibility', kind, flush=True)
    elif case == 'pending_startup':
        from runtime.daemon.org_state import OrgState
        from runtime.config import Settings
        with ns['s3_fixture'](released=True) as f:
            for generation in range(3):
                asyncio.run(put(f, ns['setup_command'](f, 'startup-%02d' % generation, generation)))
            _damage(f.conn, 'workflow_seq_definitions',
                'DELETE FROM workflow_seq_definitions WHERE identity=? AND version=2', ('release/happyranch/coding',))
            before = {table: tuple(tuple(row) for row in f.conn.execute('SELECT * FROM '+table))
                for table in ('workflow_seq_settings', 'workflow_seq_settings_operations')}
            # No synthetic live session needs host recovery on this reload.
            f.conn.execute("UPDATE tasks SET status='completed',current_session_id=NULL WHERE id=?", (f.source.id,))
            f.conn.commit()
            f.org.close()
            loaded = OrgState.load(slug='scratch', root=f.root, settings=Settings())
            try:
                conn = loaded.db._conn
                assert conn.execute('SELECT 1 FROM workflow_seq_definitions WHERE identity=? AND version=2',
                    ('release/happyranch/coding',)).fetchone(), 'startup left pending catalog unregistered'
                assert all(tuple(tuple(row) for row in conn.execute('SELECT * FROM '+table)) == value
                    for table, value in before.items()), 'startup changed saved settings/receipts'
                assert conn.execute('SELECT count(*) FROM workflow_seq_runs').fetchone()[0] == 0
            finally:
                loaded.close()
        print('PASS PR3 pending_startup real private OrgState.load preserved settings', flush=True)
    elif case == 'pending_registration':
        from runtime.workflows.sequential_builtin import SequentialBuiltinStore
        from runtime.workflows.coding_builtin import CodingBuiltinStore
        rows = []
        for size in (2, 4, 8):
            with ns['s4fixture']() as f:
                for generation in range(size):
                    asyncio.run(put(f, ns['setup_command'](f, 'catalog-%02d' % generation, generation)))
                _damage(f.conn, 'workflow_seq_definitions',
                    'DELETE FROM workflow_seq_definitions WHERE identity=? AND version=2', ('release/happyranch/coding',))
                before = {table: tuple(tuple(row) for row in f.conn.execute('SELECT * FROM '+table))
                    for table in ('workflow_seq_settings', 'workflow_seq_settings_operations', 'workflow_seq_runs')}
                native = []
                native_budgets = {}
                suffix = CodingBuiltinStore._native_suffix
                def census(store: Any, conn: sqlite3.Connection, budget: Any, states: dict, after: int) -> int:
                    native_budgets[id(budget)] = budget
                    opening = {key: getattr(budget, key) for key in ('consumed', 'accepted_rows', 'traversed')}
                    try:
                        return suffix(store, conn, budget, states, after)
                    finally:
                        native.append({key: getattr(budget, key)-value for key, value in opening.items()})
                with patch.object(CodingBuiltinStore, '_native_suffix', census):
                    rows.append(_measure('settings_generations', size, 'pending-registration',
                        lambda: SequentialBuiltinStore(f.org).ensure_registered()))
                print('PR3_NATIVE_CENSUS', json.dumps(dict(size=size,
                    audit_rows=f.conn.execute("SELECT count(*) FROM audit_log WHERE action='team_move_native_writer'").fetchone()[0],
                    totals={key: sum(getattr(budget, key) for budget in native_budgets.values()) for key in native[0]}), sort_keys=True), flush=True)
                assert f.conn.execute('SELECT 1 FROM workflow_seq_definitions WHERE identity=? AND version=2',
                    ('release/happyranch/coding',)).fetchone()
                assert all(tuple(tuple(row) for row in f.conn.execute('SELECT * FROM '+table)) == value
                    for table, value in before.items())
        # Native census has its own non-_Budget ledger; the shared observer
        # above already excludes its bytes/work/rows, but includes enclosing SQL.
        _flat(rows)
        print('PASS PR3 pending_registration current settings, native census retained', flush=True)
    else:
        raise AssertionError(case)


def _same(actual: dict, expected: dict) -> None:
    assert actual == expected, (json.dumps(actual, sort_keys=True), json.dumps(expected, sort_keys=True))
