"""D38 cases in the existing private schema-load venue; no host launches."""
from __future__ import annotations

from contextlib import contextmanager, nullcontext
import json
import os
import tempfile
import time
from unittest.mock import patch

from runtime.config import Settings
from runtime.daemon.org_state import OrgState
from runtime.infrastructure import workflow_schema_load as load
from runtime.workflows.sequential_history import read_sequential_history
from scripts.workflow_run_baseline import _batch, _finish, _measure
from scripts.workflow_run_write_cases import _damage


CASES = ('startup_light', 'startup_corruption', 'startup_registration', 'startup_cost',
         'startup_compatibility_old_layout', 'startup_compatibility_engine1',
         'startup_compatibility_retained_owner', 'startup_compatibility_unsupported')


@contextmanager
def _owners():
    """Observe the actual load owner, without replacing any validation owner."""
    from runtime.daemon import org_state
    original = org_state.org_load_validation
    observed = []

    @contextmanager
    def watch(*args, **kwargs):
        with original(*args, **kwargs):
            owner = load._current.get()
            observed.append(owner)
            yield owner

    with patch.object(org_state, 'org_load_validation', watch):
        yield observed


def _reload(f):
    f.org.close()
    with _owners() as owners:
        loaded = OrgState.load(slug='scratch', root=f.root, settings=Settings())
    assert len(owners) == 1
    return loaded, owners[0]


def _light(ns):
    with ns['s5fixture'](admitted=False) as f:
        _batch(ns, f, 'light')
        with load.org_load_validation(f.db, org_slug='scratch'):
            owner = load._current.get()
            fact = load.read_workflow_schema_for_org_load(f.conn, expected_org_slug='scratch', schema_only=True)
            assert isinstance(fact, load.SchemaCertificate), 'eligible startup fabricated/reused complete inventory'
            assert fact.layout.pending and not hasattr(fact, 'retained')
            assert owner.sequential_saved is None and owner.full_runs == 0
            load.read_workflow_schema_for_org_load(f.conn, expected_org_slug='scratch')
            assert owner.sequential_saved is not None and owner.full_runs == 1
            fact = load.read_workflow_schema_for_org_load(f.conn, expected_org_slug='scratch', schema_only=True)
            assert isinstance(fact, load.SchemaCertificate) and owner.full_runs == 1, 'light path borrowed complete certificate'
        # The flag cannot turn a non-load safety reader into a schema reader.
        public = load.read_workflow_schema_for_org_load(f.conn, expected_org_slug='scratch', schema_only=True)
        assert type(public) is tuple and public == read_sequential_history(f.conn, expected_org_slug='scratch', settle_records=False).retained
        loaded, owner = _reload(f)
        try:
            assert owner.light_reads >= 6 and owner.full_runs == 0, (owner.light_reads, owner.full_runs)
            assert loaded._workflow_light_audit_pending, 'light attachment lost audit obligation'
            assert loaded.db.get_task(f.source.id) is not None
        finally:
            loaded.close()
        print('PASS D38 light cold attach: all named consumers, distinct schema fact, public complete', flush=True)


def _compatibility(ns, cause):
    from scripts.workflow_pending_layout_cases import _classic_fixture
    creation = patch.dict(ns, initialize_fresh_org_database=_classic_fixture) if cause == 'old_layout' else nullcontext()
    with creation, ns['s5fixture'](admitted=False) as f:
        _batch(ns, f, 'compatibility')
        if cause == 'engine1':
            ns['s7legacy'](f)
            # Finished engine-1 is still a positive compatibility fact.
            _damage(f.conn, 'workflow_seq_runs', "UPDATE workflow_seq_runs SET state='completed' WHERE engine_version=1", ())
        elif cause == 'retained_owner':
            _damage(f.conn, 'workflow_task_ownership', "UPDATE workflow_task_ownership SET kind='document',owner_id='missing-retained' WHERE task_id=?", (f.source.parent_task_id,))
        elif cause == 'unsupported':
            f.conn.execute('INSERT INTO workflow_coding_mappings VALUES (?,?,?,?,?,?,?,?,?,?)',
                ('hidden-mapping', 'scratch', 'release/happyranch/coding', 1, 'founder',
                 'hidden-op', 'a'*64, b'{}', 'b'*64, '2031-01-01'))
            f.conn.commit()

        def outcome(schema_only):
            with load.org_load_validation(f.db, org_slug='scratch'):
                owner = load._current.get()
                try:
                    value = load.read_workflow_schema_for_org_load(f.conn, expected_org_slug='scratch', schema_only=schema_only)
                    result = ('returned', value)
                except ValueError as exc:
                    result = ('refused', str(exc))
                assert owner.light_reads == 0, cause + ' compatibility took light path'
                return result

        assert outcome(True) == outcome(False), cause + ' changed complete result/refusal'
        print('PASS D38 compatibility exact complete result/refusal', cause, flush=True)


def _corruption(ns):
    from runtime.daemon import workflow_logical_audit as audit
    from runtime.models import TaskRecord
    from runtime.workflows.sequential_cancel import guard_ordinary_ancestor
    with ns['s5fixture'](admitted=False) as f, tempfile.TemporaryDirectory(prefix='light-audit-') as scratch:
        _batch(ns, f, 'light-corruption')
        # A supported ownership relation with a damaged owner, outside startup's
        # own actions. D1 must not become a global owner/orphan validation.
        task = 'TASK-d38-untouched'
        f.db.insert_task(TaskRecord(id=task, assigned_agent='s3_author', brief='Untouched ordinary leaf'))
        guard_ordinary_ancestor(f.org, task)
        _damage(f.conn, 'workflow_task_ownership',
            "UPDATE workflow_task_ownership SET version=2,kind='seq_visit',owner_id='missing-visit' WHERE task_id=?", (task,))
        loaded, owner = _reload(f)
        try:
            assert owner.light_reads >= 6 and owner.full_runs == 0
            changes = loaded.db._conn.total_changes
            before = loaded.db.get_task(task)
            try:
                guard_ordinary_ancestor(loaded, task)
            except ValueError as exc:
                assert 'ownership' in str(exc), str(exc)
            else:
                raise AssertionError('act accepted damaged supported ownership')
            assert loaded.db._conn.total_changes == changes and loaded.db.get_task(task) == before
            try:
                read_sequential_history(loaded.db._conn, expected_org_slug='scratch')
            except ValueError:
                pass
            else:
                raise AssertionError('public complete reader ignored damaged owner')
            state = audit._initial()
            state['next_domain'] = audit.DOMAINS.index('ownership')
            parent = os.open(scratch, os.O_RDONLY | os.O_DIRECTORY)
            try:
                report = audit._cycle(f.root, 'scratch', parent, state, time.monotonic()+20)
                assert report['outcome'] == 'incomplete' and state['findings'] > 0
                findings = [json.loads(row[0]) for row in loaded.db._conn.execute(
                    'SELECT payload FROM audit_log WHERE action=?', (audit.FINDING_ACTION,))]
                assert any(row['domain'] == 'ownership' for row in findings), findings
            finally:
                os.close(parent)
        finally:
            loaded.close()
        print('PASS D38 untouched supported damage attaches; ordinary cancel boundary refuses; audit durably reports', flush=True)


def _registration(ns):
    from scripts.workflow_setup_scope_cases import setup_scope_cases
    # Extend the existing real pending-registration keeper with actual light
    # owner observation, rather than duplicating settings/receipt fixtures.
    with _owners() as owners:
        setup_scope_cases(ns, 'pending_startup')
    assert owners and all(owner.light_reads >= 6 and owner.full_runs == 0 for owner in owners)
    print('PASS D38 pending registration uses light cold load and original native safety', flush=True)


def _cost(ns):
    rows = []
    for finished in (0, 2, 6):
        for unfinished in (1, 2, 3):
            with ns['s5fixture'](admitted=False) as f:
                for index in range(finished):
                    _batch(ns, f, 'finished-%02d' % index)
                    _finish(ns, f)
                for index in range(unfinished):
                    _batch(ns, f, 'unfinished-%02d' % index)
                def attach():
                    loaded, owner = _reload(f)
                    try:
                        assert owner.light_reads >= 6 and owner.full_runs == 0
                    finally:
                        loaded.close()
                row = _measure('finished=%d,unfinished' % finished, unfinished, 'light-startup', attach)
                assert row['status'] == 'returned', row
                rows.append(row)
    for counter in ('consumed', 'traversed', 'accepted_rows', 'sql_steps'):
        values = [row['totals'][counter] for row in rows]
        assert len(set(values)) == 1, ('startup cost grew with unrelated history', counter, values)
    print('PASS D38 measured flat complete startup bytes/work/rows/SQL for finished0/2/6 x unfinished1/2/3', flush=True)


def startup_light_cases(ns, case):
    if case.startswith('startup_compatibility_'):
        _compatibility(ns, case.removeprefix('startup_compatibility_'))
    else:
        globals()['_' + case.removeprefix('startup_')](ns)
