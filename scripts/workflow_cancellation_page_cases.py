"""D39 paged finish selection with real fences and original closure proofs."""
from __future__ import annotations

import time

from runtime.workflows.sequential_cancellation_tail import drain_source_cancellations
from runtime.workflows.sequential_control import native_cancel_fence_uncommitted
from scripts.workflow_run_baseline import _batch, _finish
from scripts.workflow_run_write_cases import _damage, _refused


def cancellation_page_cases(ns: dict) -> None:
    if ns.get('pr2_classic'):
        with ns['s5fixture']() as f:
            ns['s5release'](f)
            ns['s4closed'](f, f.ids.visit_id)
            capture = f.org.workflow_authority.capture_admission()
            with f.org.workflow_authority.admission_writer(capture) as conn:
                native_cancel_fence_uncommitted(conn, f.db, org_slug='scratch', run_id=f.ids.run_id,
                    compiled=f.compiled, authority=f.org.workflow_authority, capture=capture,
                    origin='founder_cancel', deadline=time.monotonic()+5)
            drain_source_cancellations(f.org, f.source.id)
            assert tuple(f.conn.execute('SELECT state,terminal_outcome FROM workflow_seq_runs WHERE id=?',
                (f.ids.run_id,)).fetchone()) == ('finished', 'cancelled')
            assert not getattr(f.db, '_cancellation_tail_cursors', {})
        print('PASS D39 cancellation_tail classic original finish', flush=True)
        return
    with ns['s5fixture'](admitted=False, recoveries=2) as f:
        for index in range(32):
            _batch(ns, f, 'tail-history-%04d' % index)
            _finish(ns, f)
        remaining = f.remaining
        f.remaining = (remaining, remaining)
        _batch(ns, f, 'tail-selected', count=2)
        ns['s5release'](f)
        members = f.batch_ids
        for member in members:
            f.ids = member
            ns['s4closed'](f, member.visit_id)
            capture = f.org.workflow_authority.capture_admission()
            with f.org.workflow_authority.admission_writer(capture) as conn:
                native_cancel_fence_uncommitted(conn, f.db, org_slug='scratch', run_id=member.run_id,
                    compiled=f.compiled, authority=f.org.workflow_authority, capture=capture,
                    origin='founder_cancel', deadline=time.monotonic()+5)
        def state(member):
            return tuple(f.conn.execute('SELECT state,progress,terminal_outcome,cas FROM workflow_seq_runs WHERE id=?',
                (member.run_id,)).fetchone())
        before = [state(member) for member in members]
        original_proofs = tuple(tuple(row) for row in f.conn.execute(
            'SELECT * FROM workflow_seq_evidence WHERE run_id=? ORDER BY id', (members[1].run_id,)))
        assert all(row[:2] == ('running', 'cancelling') for row in before)
        # Projection-only non-candidates exercise page 33 without removing the cap.
        _damage(f.conn, 'workflow_seq_runs', "UPDATE workflow_seq_runs SET state='held',progress=NULL, "
            "terminal_outcome=NULL,held_node_id='develop',held_event_id=last_event_id WHERE state='finished'", ())
        drain_source_cancellations(f.org, f.source.id)
        assert [state(member) for member in members] == before, 'tail filtered before its bounded candidate page'
        assert f.db._cancellation_tail_cursors[f.source.id] > 0
        from runtime.workflows.sequential_return import returned_run_ids
        assert returned_run_ids(f.dispatcher) == (), 'eligible @2 rediscovered a retained return'
        last_event, digest = f.conn.execute('SELECT id,event_digest FROM workflow_seq_events WHERE run_id=? '
            'ORDER BY sequence DESC LIMIT 1', (members[1].run_id,)).fetchone()
        _damage(f.conn, 'workflow_seq_events', 'UPDATE workflow_seq_events SET event_digest=? WHERE id=?', ('0'*64, last_event))
        _refused(lambda: drain_source_cancellations(f.org, f.source.id), 'workflow_seq_digest_invalid')
        assert state(members[0])[:3] == ('finished', None, 'cancelled'), 'earlier finish rolled back with later refusal'
        assert state(members[1]) == before[1], 'refused return lost its original fence'
        assert tuple(tuple(row) for row in f.conn.execute('SELECT * FROM workflow_seq_evidence WHERE run_id=? ORDER BY id',
            (members[1].run_id,))) == original_proofs, 'refused finish changed original proof custody'
        assert f.conn.execute("SELECT count(*) FROM workflow_seq_evidence WHERE run_id=? AND visit_id=? AND kind IN ('terminal','outer')",
            (members[1].run_id, members[1].visit_id)).fetchone()[0] == 2, 'refused finish lost visit proofs'
        _damage(f.conn, 'workflow_seq_events', 'UPDATE workflow_seq_events SET event_digest=? WHERE id=?', (digest, last_event))
        drain_source_cancellations(f.org, f.source.id)  # wrap over the non-candidate page
        drain_source_cancellations(f.org, f.source.id)
        assert all(state(member)[:3] == ('finished', None, 'cancelled') for member in members)
        assert f.source.id not in f.db._cancellation_tail_cursors
    print('PASS D39 cancellation_tail candidate32/33, independent finish commits, rollback/proof custody and retry', flush=True)
