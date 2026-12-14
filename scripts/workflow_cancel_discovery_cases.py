"""D41 cancellation cases in the existing private S6b schema venue."""
from __future__ import annotations

import asyncio
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
import json
from typing import Any
from unittest.mock import patch

from runtime.workflows import sequential_cancel_selection as selection
from runtime.workflows.sequential_history import _ReadBudget, _sql_budget


@contextmanager
def _unchanged_admission(f: Any) -> Iterator[None]:
    """Observe rollback of the public cancellation and its publication lease."""
    transaction = f.org.workflow_authority._admission_transaction
    @contextmanager
    def observed() -> Iterator[Any]:
        before = f.conn.serialize()
        try:
            with transaction() as conn:
                yield conn
        finally:
            assert f.conn.serialize() == before, 'refused public cancel changed database bytes'
    with patch.object(f.org.workflow_authority, '_admission_transaction', side_effect=observed) as writer:
        yield
    assert writer.call_count == 1, 'refused public cancel bypassed observed admission'


def _select(f, target, cascade, *, selector=None):
    before = f.conn.serialize()
    f.conn.execute('BEGIN IMMEDIATE')
    budget = _ReadBudget()
    try:
        with _sql_budget(f.conn, budget), selection.planning_scope(f.conn, budget):
            value = (selector or selection.select_cancel)(f.conn, org_slug='scratch', task_id=target,
                cascade=cascade, budget=budget)
        return value
    finally:
        f.conn.rollback()
        assert f.conn.serialize() == before, 'selection changed database bytes'


def parity_cases(ns):
    """Literal selected families/exclusions, including source terminal paths."""
    from runtime.workflows.sequential_cancel_owners import CancelOwners, capture_member_cancel
    for operation in ('point', 'cascade', 'source_fence', 'member'):
        with ns['s6fixture']() as f:
            ns['s6ordinary'](f, task_id='discovery-outside', status='completed', sid=None)
            if operation == 'source_fence':
                f.conn.execute("UPDATE tasks SET status='failed',block_kind=NULL WHERE id=?", (f.source.id,))
                f.conn.commit()
            target = f.batch_ids[1]
            if operation == 'member':
                capture = f.org.workflow_authority.capture_admission()
                with f.org.workflow_authority.admission_writer(capture) as conn, ExitStack() as captures, \
                        patch.object(CancelOwners, 'capture', wraps=CancelOwners.capture) as captured:
                    # Admission owns an INSERT/DELETE lease outside capture;
                    # secure_delete=OFF retains its deleted token's bytes.
                    before, changes = conn.serialize(), conn.total_changes
                    capture_member_cancel(f.org, conn, target.run_id, captures)
                    assert set(captured.call_args.args[2]) == {target.carrier_task_id, target.visit_task_id}
                    assert conn.serialize() == before, 'member capture changed database bytes'
                    assert conn.total_changes == changes, 'member capture wrote rows'
            else:
                source = operation != 'point'
                value = _select(f, f.source.id if source else target.visit_task_id, source)
                expected = ({f.source.id} | {key for ids in f.batch_ids for key in
                    (ids.carrier_task_id, ids.visit_task_id)}) if source else {target.carrier_task_id, target.visit_task_id}
                assert set(value.tasks) == expected, (operation, set(value.tasks), expected)
                assert set(value.runs) == ({ids.run_id for ids in f.batch_ids} if source else {target.run_id})
                assert 'discovery-outside' not in value.tasks and 's5-parent' not in value.tasks
            print('PASS D41 parity ' + operation + ' literal selected families/exclusions and byte-identical planning', flush=True)


def mislinked_cases(ns):
    """Unfinished displaced carrier refuses; finished displaced carrier excluded."""
    from fastapi import HTTPException
    from runtime.daemon.routes.tasks import cancel_task, CancelBody
    for finished in (False, True):
        with ns['s6fixture']() as f:
            displaced = f.batch_ids[0]
            if finished:
                reply = asyncio.run(cancel_task(displaced.carrier_task_id, CancelBody(cascade=True), f.org))
                assert reply['ok']
            state = f.conn.execute('SELECT state FROM workflow_seq_runs WHERE id=?', (displaced.run_id,)).fetchone()[0]
            assert state == ('finished' if finished else 'held')
            f.conn.execute('UPDATE tasks SET parent_task_id=? WHERE id=?', ('s5-parent', displaced.carrier_task_id))
            f.conn.commit()
            before = f.conn.serialize()
            try:
                value = _select(f, f.source.id, True)
            except ValueError as exc:
                assert not finished and str(exc) == 'workflow_seq_ownership_native_conflict', (finished, str(exc))
            else:
                assert finished, 'unfinished displaced carrier silently omitted'
                assert set(value.runs) == {f.batch_ids[1].run_id}
                assert set(value.tasks) == {f.source.id, f.batch_ids[1].carrier_task_id, f.batch_ids[1].visit_task_id}
            assert f.conn.serialize() == before
            displaced_rows = tuple(tuple(row) for row in f.conn.execute('SELECT * FROM workflow_seq_runs WHERE id=?', (displaced.run_id,)))
            with ExitStack() as observations:
                if not finished:
                    observations.enter_context(_unchanged_admission(f))
                try:
                    reply = asyncio.run(cancel_task(f.source.id, CancelBody(cascade=True), f.org))
                except HTTPException as exc:
                    assert not finished and exc.status_code == 409
                    assert exc.detail['code'] == 'sequential_cancellation_reconciliation_required'
                else:
                    assert finished and reply['ok'], 'D41 finished displaced carrier still blocks public cancel'
                    assert f.db.get_task(f.source.id).status == 'cancelled'
                    assert tuple(tuple(row) for row in f.conn.execute('SELECT * FROM workflow_seq_runs WHERE id=?', (displaced.run_id,))) == displaced_rows
            print('PASS D41 displaced ' + state + ' ' + ('excluded; public cancel succeeds' if finished else 'native conflict; byte-identical refusal'), flush=True)


def cost_cases(ns, *, unfinished_counts=(1, 2)):
    """Real writers seed history; observe real cancel ledgers and expansion rows."""
    from runtime.workflows.sequential_cancel_owners import CancelOwners, capture_member_cancel
    from runtime.workflows.sequential_mixed_cancel import cancel_mixed, fence_terminal_source
    from runtime.orchestrator.run_step import _RootWorktreeTransitions
    from scripts.workflow_run_baseline import _batch, _finish, _measure
    records = []
    for finished in (0, 4, 12):
        for unfinished in unfinished_counts:
            with ns['s5fixture'](admitted=False, recoveries=2) as f:
                # This unadmitted fixture has an unused draft Start callback.
                # It is not an admitted batch; keep it ordinary before seeding.
                f.conn.execute('UPDATE task_results SET decision_json=? WHERE task_id=?',
                    ('{"action":"done"}', f.source.id))
                # Keep result identity width fixed across genuine earlier batches.
                f.conn.execute("UPDATE sqlite_sequence SET seq=1000000 WHERE name='task_results'")
                f.conn.commit()
                for index in range(finished):
                    _batch(ns, f, 'discovery-history-%04d' % index)
                    _finish(ns, f)
                    sid = 'discovery-consume-%04d' % index
                    ns['s5newsession'](f, sid)
                    page = ns['s5page'](f, sid, write=True)
                    ns['s5consume'](f, sid, dict(action='workflow_wait',
                        consume_notifications=[row['notification_id'] for row in page['notifications']]),
                        lambda: dict(wait=True))
                _batch(ns, f, 'discovery-live-0000')
                ns['s5release'](f)
                target = f.ids
                label_digits = len(str(f.conn.execute(
                    'SELECT rowid FROM workflow_seq_runs WHERE id=?', (target.run_id,)).fetchone()[0]))
                if unfinished == 2:
                    _batch(ns, f, 'discovery-live-0001')
                    ns['s5release'](f)
                assert f.conn.execute("SELECT count(*) FROM workflow_seq_runs WHERE state='finished'").fetchone()[0] == finished
                assert f.conn.execute("SELECT count(*) FROM workflow_seq_runs WHERE state IN ('running','held')").fetchone()[0] == unfinished
                for operation in ('point', 'member', 'single_run', 'cascade', 'source_fence'):
                    expansion = {'workflow_seq_runs': 0, 'workflow_seq_source_memberships': 0}
                    original = selection._engine_rows
                    original_keys = getattr(selection, 'unfinished_keys', None)
                    def acquired_keys(*args, **kwargs):
                        keys, continuation = original_keys(*args, **kwargs)
                        expansion['workflow_seq_runs'] += len(keys) + int(continuation is not None)
                        return keys, continuation
                    def acquired(conn, table, budget, where, args, **kwargs):
                        # Attribute only the source expansion's acquisitions,
                        # excluding native walk, callback validator and fences.
                        import sys
                        frame = sys._getframe(1)
                        is_expansion = (frame.f_code.co_name == 'select_cancel'
                            and 'source' in frame.f_locals and 'children' not in frame.f_locals)
                        value = original(conn, table, budget, where, args, **kwargs)
                        if is_expansion and table in expansion:
                            expansion[table] += len(value)
                        return value
                    def call():
                        if operation == 'member':
                            capture = f.org.workflow_authority.capture_admission()
                            with f.org.workflow_authority.admission_writer(capture) as conn, ExitStack() as captures, \
                                    patch.object(CancelOwners, 'capture', wraps=CancelOwners.capture) as captured:
                                before, changes = conn.serialize(), conn.total_changes
                                capture_member_cancel(f.org, conn, target.run_id, captures)
                                assert set(captured.call_args.args[2]) == {target.carrier_task_id, target.visit_task_id}
                                assert conn.serialize() == before, 'member capture changed database bytes'
                                assert conn.total_changes == changes, 'member capture wrote rows'
                        elif operation == 'source_fence':
                            assert fence_terminal_source(f.org, f.source.id)
                        else:
                            key = f.source.id if operation == 'cascade' else target.carrier_task_id if operation == 'single_run' else target.visit_task_id
                            value = asyncio.run(cancel_mixed(f.org, key, cascade=operation != 'point',
                                actor='founder', rationale='D41 measured stop', transitions=_RootWorktreeTransitions()))
                            expected = {target.carrier_task_id, target.visit_task_id}
                            if operation != 'cascade':
                                assert set(value['tasks']) == expected
                            value['owners'].seal(failed=False)
                    # Existing reopen venue resets SQLite progress tick phase.
                    # Roll back the private saved copy after each public write.
                    import sqlite3
                    with sqlite3.connect(':memory:') as saved:
                        f.conn.backup(saved)
                        if operation == 'source_fence':
                            f.db.update_task(f.source.id, status='failed', block_kind=None)
                        with ns['s5reopen'](f) as fresh, patch.object(f.db, '_conn', fresh), \
                                patch.object(selection, '_engine_rows', acquired), ExitStack() as observers:
                            if original_keys is not None:
                                observers.enter_context(patch.object(selection, 'unfinished_keys', acquired_keys))
                            # Public writers acquire their own transactions.
                            fresh.rollback()
                            row = _measure('same_source_finished', finished, operation, call, provenance=
                                'real cancellation transaction/owner; separate original batches; consumed finished history; excludes route parent wake/thread followup')
                        saved.backup(f.conn)
                    assert row['status'] == 'returned', row
                    record = dict(finished=finished, unfinished=unfinished, operation=operation,
                        label_digits=label_digits, totals=row['totals'], expansion=expansion)
                    records.append(record)
                    print('D41_COST ' + json.dumps(record, sort_keys=True), flush=True)
    for unfinished in unfinished_counts:
        for operation in ('cascade', 'source_fence'):
            rows = [r for r in records if r['operation'] == operation and r['unfinished'] == unfinished]
            assert all(row['expansion'] == rows[0]['expansion'] for row in rows), (operation, rows)
            assert rows[0]['expansion'] == dict(workflow_seq_runs=2 * unfinished, workflow_seq_source_memberships=unfinished), rows
    print('PASS D41 source expansion keys/full-runs/memberships flat at fixed unfinished count', flush=True)
    # Carrier/visit task briefs contain the real RUN-N header. Moving from
    # RUN-1/5 to RUN-13 adds one byte at each existing brief acquisition:
    # 225 for point/single-run, 50 for member. Pre-header production is flat;
    # its difference from RUN-1 is exactly 20 times these same read counts.
    # Permit only that exact input-byte delta; rows, work and SQL stay equal.
    label_byte_reads = dict(point=225, member=50, single_run=225)
    for operation, reads in label_byte_reads.items():
        rows = [r for r in records if r['operation'] == operation]
        for row in rows:
            expected = dict(rows[0]['totals'])
            expected['consumed'] += reads * (row['label_digits'] - rows[0]['label_digits'])
            assert row['totals'] == expected, (operation, row, expected)
    print('PASS D41 exact point/member/single-run costs with RUN digit bytes; source expansion flat, total source cost grows with native subtree', flush=True)


def old_layout_cases(ns):
    """D42: real old-layout cancels and optional archived-base selection parity."""
    from dataclasses import asdict
    import hashlib
    import importlib.util
    import os
    from pathlib import Path
    import sys
    from runtime.daemon.routes.tasks import cancel_task, CancelBody
    from runtime.workflows.sequential_cancel_owners import CancelOwners, capture_member_cancel
    from runtime.workflows.sequential_history import _bytes, read_sequential_layout

    baseline = None
    if path := os.environ.get('WORKFLOW_CANCEL_BASE'):
        spec = importlib.util.spec_from_file_location('cancel_selection_archived_base', Path(path))
        baseline = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = baseline
        spec.loader.exec_module(baseline)

    def observed(f, target, cascade, selector=None):
        try:
            value = _select(f, target, cascade, selector=selector)
            return json.dumps(dict(selected=asdict(value)), sort_keys=True,
                separators=(',', ':'), default=lambda item: dict(blob_hex=item.hex())).encode('utf8')
        except ValueError as exc:
            return _bytes(dict(refusal=str(exc)))

    for operation in ('cascade', 'point', 'member', 'source_point', 'displaced_finished'):
        with ns['s6fixture'](layout='F') as f:
            assert not read_sequential_layout(f.conn).pending
            assert f.conn.execute("SELECT 1 FROM sqlite_schema WHERE name='workflow_seq_unfinished_source'").fetchone() is None
            target = f.batch_ids[1]
            if operation == 'displaced_finished':
                reply = asyncio.run(cancel_task(target.carrier_task_id, CancelBody(cascade=True), f.org))
                assert reply['ok']
                assert f.conn.execute('SELECT state FROM workflow_seq_runs WHERE id=?', (target.run_id,)).fetchone()[0] == 'finished'
                f.conn.execute('UPDATE tasks SET parent_task_id=? WHERE id=?', ('s5-parent', target.carrier_task_id))
                f.conn.commit()
            key = f.source.id if operation in ('cascade', 'source_point', 'displaced_finished') else target.visit_task_id
            cascade = operation in ('cascade', 'displaced_finished')
            actual = observed(f, key, cascade)
            decoded = json.loads(actual)
            if operation == 'displaced_finished':
                assert decoded == dict(refusal='workflow_seq_ownership_native_conflict'), (operation, decoded)
            else:
                expected = ({f.source.id} | {key for ids in f.batch_ids for key in
                    (ids.carrier_task_id, ids.visit_task_id)}) if key == f.source.id else {target.carrier_task_id, target.visit_task_id}
                assert set(decoded['selected']['tasks']) == expected, (operation, decoded)
                assert set(decoded['selected']['runs']) == ({ids.run_id for ids in f.batch_ids} if key == f.source.id else {target.run_id})
            if baseline:
                original = observed(f, key, cascade, baseline.select_cancel)
                assert actual == original, (operation, 'D42 base selection/refusal bytes differ')
                print('BASE_PARITY D42', operation, len(actual), hashlib.sha256(actual).hexdigest(), flush=True)
            if operation == 'member':
                capture = f.org.workflow_authority.capture_admission()
                with f.org.workflow_authority.admission_writer(capture) as conn, ExitStack() as captures, \
                        patch.object(CancelOwners, 'capture', wraps=CancelOwners.capture) as captured:
                    before, changes = conn.serialize(), conn.total_changes
                    capture_member_cancel(f.org, conn, target.run_id, captures)
                    assert set(captured.call_args.args[2]) == {target.carrier_task_id, target.visit_task_id}
                    assert conn.serialize() == before, 'member capture changed database bytes'
                    assert conn.total_changes == changes, 'member capture wrote rows'
                key, cascade = target.carrier_task_id, True
            if operation == 'displaced_finished':
                from fastapi import HTTPException
                with _unchanged_admission(f):
                    try:
                        asyncio.run(cancel_task(key, CancelBody(cascade=cascade), f.org))
                    except HTTPException as exc:
                        assert exc.status_code == 409 and exc.detail['code'] == 'sequential_cancellation_reconciliation_required', (operation, exc.detail)
                        refused = _bytes(dict(status=exc.status_code, detail=exc.detail))
                    else:
                        raise AssertionError('D42 compatibility refusal lost: ' + operation)
                if baseline:
                    with patch.object(selection, 'select_cancel', baseline.select_cancel), _unchanged_admission(f):
                        try:
                            asyncio.run(cancel_task(key, CancelBody(cascade=cascade), f.org))
                        except HTTPException as exc:
                            assert refused == _bytes(dict(status=exc.status_code, detail=exc.detail))
                        else:
                            raise AssertionError('archived base lost compatibility refusal')
            else:
                reply = asyncio.run(cancel_task(key, CancelBody(cascade=cascade), f.org))
                assert reply['ok'] and f.db.get_task(key).status == 'cancelled'
                assert f.conn.execute('SELECT state FROM workflow_seq_runs WHERE id=?', (target.run_id,)).fetchone()[0] == 'finished'
            print('PASS D42 old-layout', operation, 'literal selection/refusal and real public cancel', flush=True)
