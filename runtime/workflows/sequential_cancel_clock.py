"""One commit bracket per transaction with deferred engine-2 cancellations.

The lower bound survives loss of the synchronous post-COMMIT observation.
Neither clock observation is native shutdown evidence.
"""
from __future__ import annotations

from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
from pathlib import Path
import re
import sqlite3
import time
from typing import Any, Iterator
from uuid import UUID

from runtime.workflows.sequential_history import _ReadBudget, _bytes, _decode, _require, _sql_budget

_CLOCK = 'sequential_cancel_clock'
_OBSERVED = 'sequential_cancel_observed'
_ELAPSED = 'sequential_cancel_elapsed'
_CONFIRMED = 'sequential_cancel_confirmed'
_INTENT = 'sequential_cancel_intent'
_TAKEN = 'sequential_cancel_stop_taken'
_RETURNED = 'sequential_cancel_stop_returned'
_DRAINED = 'sequential_cancel_drained'
_FAILURE_OBSERVED = 'sequential_cancel_failure_observed'
_CONFLICT = 'cancellation_clock_conflict'
_boot: str | None = None


def prepare_clock() -> None:
    """Read the OS boot identity before entering the admission writer."""
    global _boot
    if _boot is None and hasattr(time, 'CLOCK_BOOTTIME'):
        try:
            with Path('/proc/sys/kernel/random/boot_id').open('rb') as stream:
                _boot = UUID(stream.read(64).decode('ascii').strip()).hex
        except (OSError, ValueError):
            pass  # A process monotonic value alone cannot identify a prior boot.


def _sample(boot: str | None) -> dict:
    elapsed = time.clock_gettime_ns(time.CLOCK_BOOTTIME) if boot else time.monotonic_ns()
    return dict(utc_us=time.time_ns() // 1000, elapsed_us=elapsed // 1000, boot=boot)


def _digest(value: object) -> str:
    return hashlib.sha256(_bytes(value)).hexdigest()


def _intent(run: dict, visit: dict, event: str, body: dict, batch: int, anchor: str) -> dict:
    return dict(version=1, batch=batch, anchor=anchor, event=event, body=_digest(body),
        owner=_digest([run['org_slug'], run['id'], visit['id'], visit['task_id'],
            visit['assignment_id'], visit['principal'], visit['session_id']]))


def _insert(conn: sqlite3.Connection, visit: dict, action: str, payload: str) -> int:
    with closing(conn.execute('INSERT INTO main.audit_log(task_id,agent,action,payload,timestamp) VALUES (?,?,?,?,?)',
            (visit['task_id'], visit['principal'], action, payload, datetime.now(timezone.utc).isoformat()))) as row:
        return row.lastrowid


def _complete(conn: sqlite3.Connection, db: object, run: dict, visit: dict, budget: _ReadBudget,
              *, link: dict | None = None) -> str | None:
    """Only committed positive evidence qualifies. A null SID alone never does."""
    from runtime.workflows.sequential_jobs import no_launch_closure
    from runtime.workflows.sequential_refusals import HistoryRefusal
    if not visit['session_id']:
        if link is not None and visit['session_id'] is None:
            from runtime.workflows.sequential_cancel_prepared import retirement_proof
            return retirement_proof(conn, run, visit, link, budget)
        return None
    with closing(conn.execute("SELECT count(*) FROM workflow_seq_evidence WHERE run_id=? AND visit_id=? "
            "AND kind IN ('terminal','outer')", (run['id'], visit['id']))) as rows:
        budget.candidate()
        paired = rows.fetchone()[0] == 2
    try:
        if not paired and no_launch_closure(conn, run, visit, budget) is None:
            return None
        return _closure_digest(conn, db, run, visit, budget)
    except HistoryRefusal as exc:
        if exc.code in ('job_wait_jobs_unsettled', 'job_wait_continuation_unsettled', 'hold_unsettled'):
            return None
        raise


def _closure_digest(conn: sqlite3.Connection, db: object, run: dict, visit: dict, budget: _ReadBudget) -> str:
    from runtime.workflows.sequential_business_hold import generic_closed_visit
    from runtime.workflows.sequential_jobs import drained_jobs, require_job_drain
    # generic_closed_visit also checks the journal after the fence.
    census = (drained_jobs(conn, visit, budget, db=db) if run['progress'] == 'cancelling' else
              require_job_drain(conn, run, visit, budget, db=db))
    proof = generic_closed_visit(conn, run=run, visit=visit, budget=budget, cancellation=True)
    budget.reserve(4096)
    return _positive_digest(conn, run, visit, budget, proof, census)


def _positive_digest(conn: sqlite3.Connection, run: dict, visit: dict, budget: _ReadBudget,
                     proof: dict, census: object) -> str:
    from runtime.workflows.sequential_cancel_teardown import positive_witness
    witness = positive_witness(conn, run, visit, budget)
    return _digest([proof, census] if witness is None else [proof, census, witness])


@dataclass
class InitialStop:
    """One original opaque control. Only the linked audit facts survive a crash."""
    task_id: str
    principal: str
    control: Any = field(repr=False)
    identity: str | None
    session: str | None = field(repr=False)
    receipt: tuple[int, str, bytes] | None = None
    attempt: Any = field(default=None, repr=False)
    spent: int = 0
    previous_session: str | None = field(default=None, repr=False)

    def take(self, conn: sqlite3.Connection, visit: dict, link: dict, target: str) -> None:
        _require(self.receipt is None and self.task_id == visit['task_id']
            and self.principal == visit['principal'] and bool(self.session)
            and (self.session == visit['session_id'] or
                 (self.identity is not None and self.previous_session == visit['session_id'])), _CONFLICT)
        from runtime.orchestrator.host_supervisor import CancellationToken
        token = getattr(self.control, '__self__', None)
        if isinstance(token, CancellationToken) and self.control == token.cancel:
            self.attempt = token.current_control()
        value = dict(version=1, intent=link['intent'], target=target)
        if self.identity is not None:
            link['invocation'] = value['invocation'] = _digest([self.identity, self.session])
        raw = _bytes(value)
        ordinal = _insert(conn, visit, _TAKEN, raw.decode())
        self.receipt = (ordinal, self.principal, raw)
        link['stop'] = ordinal

    def returned(self, dispatcher: Any, delivered: bool) -> None:
        """Record call retirement only. Even a normal return cannot prove teardown."""
        with dispatcher._writer() as conn:
            budget = _ReadBudget()
            with _sql_budget(conn, budget):
                records = _receipts(conn, self.task_id, budget)
                _require(self.receipt is not None and records.get(_TAKEN) == self.receipt
                    and _RETURNED not in records, _CONFLICT)
                budget.reserve(4096)
                value = dict(version=1, take=self.receipt[0], observed=_sample(_boot),
                             result='returned' if delivered else 'exception')
                _insert(conn, dict(task_id=self.task_id, principal=self.principal), _RETURNED, _bytes(value).decode())


@dataclass
class CancellationClock:
    conn: sqlite3.Connection
    batch: int | None = None
    anchor: str | None = None
    stops: dict[str, InitialStop] = field(default_factory=dict)
    custody: dict[str, dict] = field(default_factory=dict)
    human_deadline: dict | None = None
    cleanup_start: tuple[int, str] | None = None

    def link(self, db: object, run: dict, visit: dict, event: str, body: dict, budget: _ReadBudget) -> dict:
        _require(self.conn.in_transaction, _CONFLICT)
        budget.reserve(4096 + 2 * len(_bytes(body)))
        if self.batch is None:
            self.anchor = _digest([visit['task_id'], visit['principal']])
            self.batch = _insert(self.conn, visit, _CLOCK, '{}')
        value = _intent(run, visit, event, body, self.batch, self.anchor)
        from runtime.workflows.sequential_jobs import job_membership
        value['jobs'] = job_membership(self.conn, visit, budget)
        link = dict(version=1, batch=self.batch, jobs=value['jobs'])
        from runtime.workflows.sequential_cancel_teardown import binding_at_fence
        binding = binding_at_fence(self.conn, run, visit, budget)
        if binding:
            link['host'] = value['host'] = binding
        complete = _complete(self.conn, db, run, visit, budget)
        if complete is not None:
            link['proof'] = value['proof'] = complete
        if visit['session_id'] is None:
            link['custody'] = value['custody'] = self.custody.get(visit['task_id'])
        raw = _bytes(value)
        _require(len(raw) <= 1024, _CONFLICT)
        link['intent'] = _insert(self.conn, visit, _INTENT, raw.decode())
        stop = self.stops.get(visit['task_id'])
        if stop is not None:
            budget.reserve(8192)
            stop.take(self.conn, visit, link, _digest(value))
        return link

    def before_commit(self) -> dict | None:
        """Seal a new fence or make the final decision on a prior human close."""
        if self.human_deadline is not None:
            from runtime.workflows.sequential_cancel_close import CancelCloseError
            _require(self.batch is None and self.conn.in_transaction, _CONFLICT)
            if _due(self.human_deadline, _sample(_boot)):
                raise CancelCloseError('shutdown_unconfirmed')
            return None
        if self.batch is None:
            return None
        value = dict(version=1, lower=_sample(_boot))
        with closing(self.conn.execute(
                "UPDATE main.audit_log SET payload=? WHERE id=? AND action=? AND payload='{}'",
                (_bytes(value).decode(), self.batch, _CLOCK))) as changed:
            _require(changed.rowcount == 1, _CONFLICT)
        return value

    def after_commit(self, bracket: dict | None) -> None:
        """Append once under the original DB lock. Never re-sample on recovery."""
        if bracket is None and self.cleanup_start is None:
            return
        try:
            if self.cleanup_start is not None:
                observed = _sample(_boot)
                receipt, raw = self.cleanup_start
                source, action = _EXPIRY, _FAILURE_OBSERVED
                value = dict(version=1, failure=receipt, digest=hashlib.sha256(raw.encode()).hexdigest(),
                             observed=observed)
            else:
                upper = _sample(bracket['lower']['boot'])
                receipt, raw = self.batch, _bytes(bracket).decode()
                source, action = _CLOCK, _OBSERVED
                value = dict(version=1, batch=self.batch, lower=_digest(bracket), upper=upper)
            self.conn.execute('BEGIN IMMEDIATE').close()
            # Compare the exact committed record. Never overwrite committed audit
            # history, even when an earlier observation has an unknown outcome.
            with closing(self.conn.execute(
                    "INSERT INTO main.audit_log(task_id,agent,action,payload,timestamp) "
                    "SELECT task_id,agent,?,?,? FROM main.audit_log AS original "
                    "WHERE id=? AND action=? AND payload=? AND NOT EXISTS ("
                    "SELECT 1 FROM main.audit_log AS prior INDEXED BY idx_audit_log_task_id "
                    "WHERE prior.task_id=original.task_id AND prior.id>original.id AND prior.action=?)",
                    (action, _bytes(value).decode(), datetime.now(timezone.utc).isoformat(),
                     receipt, source, raw, action))) as appended:
                _require(appended.rowcount == 1, _CONFLICT)
            self.conn.commit()
        except (sqlite3.Error, ValueError, OSError):
            # The caller already committed the fence/result. A lost observation
            # keeps the fence lower bound or withholds active failure retries.
            if self.conn.in_transaction:
                self.conn.rollback()


def _receipts(conn: sqlite3.Connection, task: str, budget: _ReadBudget) -> dict:
    """One intent per step. Only a batch anchor also has a lower and optional upper."""
    budget.reserve(1024)
    records = {}
    with closing(conn.execute(
            "SELECT id, action, "
            "CASE WHEN typeof(agent)='text' AND length(CAST(agent AS BLOB))<=1024 THEN agent END, "
            "CASE WHEN typeof(payload)='text' AND length(CAST(payload AS BLOB))<=1024 THEN payload END "
            "FROM main.audit_log INDEXED BY idx_audit_log_task_id "
            "WHERE task_id=? AND action IN (?,?,?,?,?,?) LIMIT 7",
            (task, _INTENT, _CLOCK, _OBSERVED, _CONFIRMED, _TAKEN, _RETURNED))) as cursor:
        while True:
            budget.reserve(8192)
            row = cursor.fetchone()
            if row is None:
                break
            budget.candidate()
            key, action, agent, payload = row
            _require(action not in records and agent is not None and payload is not None, _CONFLICT)
            records[action] = (key, agent, payload.encode())
    return records


def _sample_valid(sample: object) -> bool:
    return (type(sample) is dict and sample.keys() == {'utc_us', 'elapsed_us', 'boot'}
        and all(type(sample[k]) is int and 0 <= sample[k] < 2**63 for k in ('utc_us', 'elapsed_us'))
        and (sample['boot'] is None or (type(sample['boot']) is str and len(sample['boot']) == 32
            and all(c in '0123456789abcdef' for c in sample['boot']))))


def _validate_custody(value: object) -> None:
    """A historical census is not a grant. The original journal may since have changed."""
    if value is None:
        return

    def digest(item: object) -> bool:
        return type(item) is str and len(item) == 64 and all(c in '0123456789abcdef' for c in item)

    def count(item: object) -> bool:
        return type(item) is int and 0 <= item < 2**63

    fields = {'version', 'count', 'journal'}
    _require(type(value) is dict and type(value.get('version')) is int and value['version'] == 1
             and count(value.get('count')) and value['count'] > 0 and digest(value.get('journal')), _CONFLICT)
    if value.keys() == fields:
        return
    repos = value.get('repositories')
    _require(value.keys() == fields | {'owner', 'generation', 'queue', 'repositories'}
             and value['count'] == 1 and digest(value['owner']) and count(value['generation'])
             and value['queue'] in ('journal', 'registered') and type(repos) is dict
             and repos.keys() == {'count', 'digest'} and count(repos['count']) and digest(repos['digest'])
             and (repos['count'] or repos['digest'] == _digest({})), _CONFLICT)


def validate_clock(conn: sqlite3.Connection, run: dict, visit: dict, event: str,
                   body: dict, budget: _ReadBudget, *, grant: bool = False) -> dict | None:
    """Check both directions, including apparently legacy deferred events."""
    receipts = _receipts(conn, visit['task_id'], budget)
    if 'cancel_clock' not in body:
        if receipts:
            from runtime.workflows.sequential_cancel_legacy import recovered
            _require(receipts.keys() - {_CONFIRMED} == {_INTENT}, _CONFLICT)
            result = recovered(conn, run, visit, event, body, receipts[_INTENT], budget)
            return _observations(conn, run, visit, event, dict(intent=result['legacy']), result,
                                 receipts, result['legacy'], budget, grant=grant)
        with closing(conn.execute(
                "SELECT 1 FROM main.audit_log INDEXED BY idx_audit_log_task_id "
                "WHERE task_id=? AND action=? LIMIT 1", (visit['task_id'], _ELAPSED))) as rows:
            budget.candidate()
            _require(not receipts and rows.fetchone() is None, _CONFLICT)
        return None
    link = body['cancel_clock']
    required = {'version', 'batch', 'intent', 'jobs'}
    if visit['session_id'] is None:
        required.add('custody')
    _require(type(link) is dict and link.keys() - {'proof', 'host', 'stop', 'invocation'} == required
        and all(type(v) is int and 0 < v < 2**63 for k, v in link.items() if k not in ('proof', 'jobs', 'host', 'invocation', 'custody'))
        and link['version'] == 1 and link['batch'] < link['intent'], _CONFLICT)
    budget.reserve(4096)
    with closing(conn.execute(
            "SELECT task_id FROM main.audit_log WHERE id=? AND action=? "
            "AND typeof(task_id)='text' AND length(CAST(task_id AS BLOB))<=1024",
            (link['batch'], _CLOCK))) as cursor:
        row = cursor.fetchone()
    budget.candidate()
    _require(row is not None, _CONFLICT)
    anchor = row[0]
    batch = receipts
    if anchor != visit['task_id']:
        _require(receipts.keys() - {_CONFIRMED, _TAKEN, _RETURNED} == {_INTENT}, _CONFLICT)
        batch = _receipts(conn, anchor, budget)
    _require(_CLOCK in batch and _INTENT in batch, _CONFLICT)
    key, agent, clock = batch[_CLOCK]
    # The anchor placeholder and first intent are consecutive AUTOINCREMENT
    # inserts in one writer transaction, before any event or task mutation.
    _require(key == link['batch'] and batch[_INTENT][:2] == (key + 1, agent), _CONFLICT)
    unsigned = {k: v for k, v in body.items() if k != 'cancel_clock'}
    budget.reserve(2 * len(_bytes(unsigned)))
    expected = _intent(run, visit, event, unsigned, key, _digest([anchor, agent]))
    from runtime.workflows.sequential_jobs import job_membership
    expected['jobs'] = job_membership(conn, visit, budget)
    _require(link['jobs'] == expected['jobs'], _CONFLICT)
    from runtime.workflows.sequential_cancel_teardown import binding_at_fence
    binding = binding_at_fence(conn, run, visit, budget, before=link['intent'])
    _require(('host' in link) == bool(binding) and _bytes(link.get('host')) == _bytes(binding), _CONFLICT)
    if binding:
        expected['host'] = binding
    if 'custody' in link:
        _require('proof' not in link, _CONFLICT)
        _validate_custody(link['custody'])
        expected['custody'] = link['custody']
        from runtime.workflows.sequential_cancel_prepared import validate_close
        validate_close(conn, visit, link, _bytes(expected), budget)
    if 'proof' in link:
        _require(type(link['proof']) is str and len(link['proof']) == 64 and _CONFIRMED not in receipts, _CONFLICT)
        expected['proof'] = link['proof']
    _require(receipts.get(_INTENT) == (link['intent'], visit['principal'], _bytes(expected)), _CONFLICT)
    if 'stop' in link:
        take = link['stop']
        budget.reserve(8192)
        target = dict(version=1, intent=link['intent'], target=_digest(expected))
        if 'invocation' in link:
            identity = link['invocation']
            _require(type(identity) is str and len(identity) == 64
                and all(c in '0123456789abcdef' for c in identity), _CONFLICT)
            if (link.get('custody') or {}).get('owner') is not None:
                _require(link['custody']['owner'] == identity, _CONFLICT)
            target['invocation'] = identity
        else:
            _require(bool(visit['session_id']), _CONFLICT)
        _require(take == link['intent'] + 1 and receipts.get(_TAKEN) == (take, visit['principal'], _bytes(target)), _CONFLICT)
        if _RETURNED in receipts:
            ordinal, principal, raw = receipts[_RETURNED]
            end = _decode(raw, budget)
            _require(ordinal > take and principal == visit['principal'] and type(end) is dict
                and _sample_valid(end.get('observed')) and end.get('result') in ('returned', 'exception')
                and raw == _bytes(dict(version=1, take=take, observed=end['observed'], result=end['result'])), _CONFLICT)
    else:
        _require('invocation' not in link and _TAKEN not in receipts and _RETURNED not in receipts, _CONFLICT)
    if clock == b'{}':
        from runtime.workflows.sequential_run_read_set import cancellation_clock
        _require(cancellation_clock(conn).batch == key and _OBSERVED not in batch, _CONFLICT)
        return {}
    bracket = _decode(clock, budget)
    _require(type(bracket) is dict and bracket.keys() == {'version', 'lower'} and _bytes(bracket) == clock
        and type(bracket['version']) is int and bracket['version'] == 1 and _sample_valid(bracket['lower']), _CONFLICT)
    lower = bracket['lower']
    upper = None
    if _OBSERVED in batch:
        observed, principal, raw = batch[_OBSERVED]
        witness = _decode(raw, budget)
        _require(type(witness) is dict and observed > link['intent'] and principal == agent, _CONFLICT)
        upper = witness.get('upper')
        _require(_sample_valid(upper) and upper['boot'] == lower['boot']
            and upper['elapsed_us'] >= lower['elapsed_us']
            and raw == _bytes(dict(version=1, batch=key, lower=_digest(bracket), upper=upper)), _CONFLICT)
    result = dict(bracket, upper=upper)
    after = max(link['intent'], batch.get(_OBSERVED, (0,))[0])
    return _observations(conn, run, visit, event, link, result, receipts, after, budget, grant=grant)


def _observations(conn: sqlite3.Connection, run: dict, visit: dict, event: str, link: dict,
                  result: dict, receipts: dict, after: int, budget: _ReadBudget, *, grant: bool) -> dict:
    _restore_elapsed(conn, visit, link, result, after, budget, grant=grant)
    if _CONFIRMED in receipts:
        ordinal, principal, raw = receipts[_CONFIRMED]
        value = _decode(raw, budget)
        _require(type(value) is dict and principal == visit['principal'] and ordinal > after
            and ordinal > result.get('elapsed', {}).get('receipt', 0)
            and _sample_valid(value.get('observed')) and not _due(result, value['observed']), _CONFLICT)
        _require(raw == _bytes(_witness(event, link, result, value['observed'], value.get('proof'))), _CONFLICT)
        result['confirmed'] = dict(receipt=ordinal, proof=value['proof'], digest=_digest(value))
    elif 'proof' in link:
        result['confirmed'] = dict(receipt=link['intent'], proof=link['proof'])
    if 'confirmed' in result:
        if visit['session_id'] is None:
            from runtime.workflows.sequential_cancel_prepared import retirement_proof
            confirmed = result['confirmed']
            digest = retirement_proof(conn, run, visit, link, budget, before=confirmed['receipt'])
            _require(digest is not None and confirmed['proof'] == digest
                     and _drain_row(conn, visit, budget) is None, _CONFLICT)
            return result
        from runtime.workflows.sequential_business_hold import generic_closed_visit
        from runtime.workflows.sequential_jobs import drained_jobs
        _require(bool(visit['session_id']), _CONFLICT)
        proof = generic_closed_visit(conn, run=run, visit=visit, budget=budget, cancellation=True)
        _require(result['confirmed']['proof'] == _positive_digest(
            conn, run, visit, budget, proof, drained_jobs(conn, visit, budget)), _CONFLICT)
    return result


_EXPIRY = 'sequential_cancel_expired'
SHUTDOWN_REASON = 'Shutdown unconfirmed'
_INTERVAL_US = 60_000_000


def _spent(bracket: dict, observed: dict) -> int:
    anchor = bracket['upper'] or bracket['lower']
    if anchor['utc_us'] is None:
        return _INTERVAL_US
    last = bracket.get('elapsed')
    prior = last['observed'] if last else anchor
    spent = last['spent_us'] if last else 0
    if spent == _INTERVAL_US:
        return spent
    if prior['boot'] and prior['boot'] == observed['boot']:
        # The continuous boot clock includes suspend. A wall correction in
        # either direction cannot change this boot's remaining interval.
        delta = observed['elapsed_us'] - prior['elapsed_us']
        return spent + delta if delta >= 0 else _INTERVAL_US
    delta = observed['utc_us'] - prior['utc_us']
    total = observed['utc_us'] - anchor['utc_us']
    if min(delta, total) < 0:
        return _INTERVAL_US
    # On a different identified boot even a slow wall clock cannot erase
    # time since that boot started. Count downtime once, never add it twice.
    if prior['boot'] and observed['boot']:
        delta = max(delta, observed['elapsed_us'])
    return max(total, spent + delta)


def _due(bracket: dict, observed: dict) -> bool:
    return _spent(bracket, observed) >= _INTERVAL_US


def _checkpoint(bracket: dict, intent: int, observed: dict) -> dict | None:
    last = bracket.get('elapsed')
    prior = last['observed'] if last else bracket['upper'] or bracket['lower']
    spent = min(_INTERVAL_US, _spent(bracket, observed))
    if last and last['spent_us'] == _INTERVAL_US:
        return None
    # One sample per elapsed second, plus boot changes. Keep the exact
    # microseconds, including the first reading of each new boot.
    if (observed['boot'] == prior['boot']
            and spent // 1000000 == (last['spent_us'] if last else 0) // 1000000):
        return None
    count = last['count'] + 1 if last else 1
    _require(count <= 120, _CONFLICT)
    return dict(version=1, intent=intent, previous=_digest(bracket), count=count,
                observed=observed, spent_us=spent)


_OBSERVATION = re.compile(
    r'"observed":\{"boot":(null|"[0-9a-f]{32}"),"elapsed_us":([0-9]{1,19}),"utc_us":([0-9]{1,19})\}')


def _grant_sample(raw: str, budget: _ReadBudget) -> dict:
    """Extract only the three inputs we cannot reconstruct from the prior link.

    This match never authenticates a receipt. The caller rebuilds every field
    and compares the entire canonical record before advancing the chain.
    """
    budget.reserve(4096)  # bounded match, sample, predecessor hash and regenerated receipt
    budget.work(3)
    match = _OBSERVATION.search(raw)
    _require(match is not None, _CONFLICT)
    boot, elapsed, utc = match.groups()
    return dict(boot=None if boot == 'null' else boot[1:-1], elapsed_us=int(elapsed), utc_us=int(utc))


def _restore_elapsed(conn: sqlite3.Connection, visit: dict, link: dict, bracket: dict,
                     after: int, budget: _ReadBudget, *, grant: bool) -> None:
    """Fold the step's ordered audit chain into the replay and decision digest."""
    with closing(conn.execute(
            "SELECT id,agent=?,CASE WHEN typeof(payload)='text' AND length(CAST(payload AS BLOB)) "
            "BETWEEN 1 AND 512 THEN payload END FROM main.audit_log INDEXED BY idx_audit_log_task_id "
            "WHERE task_id=? AND action=? ORDER BY id LIMIT 121",
            (visit['principal'], visit['task_id'], _ELAPSED))) as rows:
        while True:
            budget.reserve(2048)
            row = rows.fetchone()
            if row is None:
                return
            budget.candidate()
            ordinal, owner, raw = row
            _require('proof' not in link and ordinal > after and owner == 1 and raw is not None, _CONFLICT)
            if grant:
                observed = _grant_sample(raw, budget)
            else:
                value = _decode(raw.encode(), budget)
                _require(type(value) is dict, _CONFLICT)
                observed = value.get('observed')
            _require(_sample_valid(observed), _CONFLICT)
            expected = _checkpoint(bracket, link['intent'], observed)
            _require(expected is not None and _bytes(expected) == raw.encode(), _CONFLICT)
            bracket['elapsed'] = dict(expected, receipt=ordinal)
            after = ordinal


def _fence(conn: sqlite3.Connection, run: dict, visit: dict, key: str,
           budget: _ReadBudget, *, recover: bool = False,
           descriptors: dict | None = None) -> tuple[dict, dict | None]:
    from runtime.workflows.sequential_engine import _engine_rows
    from runtime.workflows.sequential_history import _hashed
    rows = _engine_rows(conn, 'workflow_seq_events', budget, 'id=? AND run_id=?', (key, run['id']),
                        descriptors=descriptors)
    _require(len(rows) == 1 and rows[0]['kind'] in ('cancelled', 'control'), _CONFLICT)
    fence = rows[0]
    body = _decode(_hashed(fence['event_bytes'], fence['event_digest']), budget)
    if descriptors is not None:
        # Grant readers do not have the full lifecycle replay around this
        # operation. Rejoin the original event and the addressed cancellation.
        from runtime.workflows.sequential_engine import _identity
        sequence = run['event_count'] - 1
        budget.work(8)
        _require(type(body) is dict and type(body.get('sequence')) is int
            and _bytes(body) == fence['event_bytes'] and key == _identity('event', run['id'], str(sequence))
            and fence['sequence'] == sequence and fence['engine_version'] == 2
            and fence['source_visit_id'] is None and fence['source_result_id'] is None
            and body.get('format') == 'workflow-sequential-storage-event@2'
            and all(body.get(k) == fence[k] for k in ('run_id', 'sequence', 'operation_key', 'kind', 'prior_digest')),
            _CONFLICT)
        with closing(conn.execute(
                "SELECT 1 FROM workflow_seq_events WHERE run_id=? AND id=? AND sequence=? AND event_digest=?",
                (run['id'], _identity('event', run['id'], str(sequence - 1)), sequence - 1,
                 fence['prior_digest']))) as prior:
            budget.candidate()
            _require(prior.fetchone() is not None, _CONFLICT)
        if fence['kind'] == 'cancelled':
            origin = body.get('origin')
            _require(body.get('visit_id') == visit['id'] and type(body.get('before_cas')) is int
                and body['before_cas'] == sequence - 2
                and fence['operation_key'] == 'native-cancel-' + str(sequence - 2)
                and type(origin) is dict and origin.get('source_task_id') == run['source_task_id']
                and origin.get('kind') in ('founder_cancel', 'source_terminal'), _CONFLICT)
        else:
            from runtime.workflows.sequential_cancel_legacy import _manager
            _manager(conn, run, key, body, budget)
    bracket = validate_clock(conn, run, visit, key, body, budget, grant=descriptors is not None)
    if recover and bracket is None:
        from runtime.workflows.sequential_cancel_legacy import attach
        attach(conn, run, visit, key, body, budget)
        bracket = validate_clock(conn, run, visit, key, body, budget)
    return fence, bracket


def _link(fence: dict, bracket: dict, budget: _ReadBudget) -> dict:
    if 'legacy' in bracket:
        return dict(intent=bracket['legacy'])
    return _decode(fence['event_bytes'], budget)['cancel_clock']


def _witness(event: str, link: dict, bracket: dict, observed: dict, proof: str) -> dict:
    return dict(version=1, fence=event, intent=link['intent'], clock=_digest(bracket),
                observed=observed, proof=proof)


def observe_confirmation(dispatcher: Any, run_id: str, *, settlement: bool = False) -> None:
    """Persist elapsed time or committed closure separately from terminal publication."""
    from runtime.workflows.sequential_engine import _engine_rows
    prepare_clock()
    writer = dispatcher._writer()
    if settlement:
        from runtime.workflows.sequential_refusals import rollback_refusals
        writer = rollback_refusals(dispatcher.org.db, writer)
    with writer as conn:
        budget = _ReadBudget()
        with _sql_budget(conn, budget):
            runs = _engine_rows(conn, 'workflow_seq_runs', budget, 'id=?', (run_id,))
            if not runs or runs[0].get('engine_version', 1) != 2 or runs[0]['progress'] != 'cancelling':
                return
            run = runs[0]
            _require(run['state'] == 'running' and run['org_slug'] == dispatcher.org.slug, _CONFLICT)
            visits = _engine_rows(conn, 'workflow_seq_visits', budget, 'id=? AND run_id=?',
                                  (run['active_visit_id'], run_id))
            _require(len(visits) == 1 and visits[0]['selected'] == 1, _CONFLICT)
            visit = visits[0]
            fence, bracket = _fence(conn, run, visit, run['last_event_id'], budget, recover=True)
            if not bracket or 'confirmed' in bracket or bracket.get('elapsed', {}).get('spent_us') == _INTERVAL_US:
                return
            link = _link(fence, bracket, budget) if visit['session_id'] is None else None
            proof = _complete(conn, dispatcher.org.db, run, visit, budget, link=link)
            observed = _sample(_boot)
            if proof is not None and not _due(bracket, observed):
                _confirm(conn, visit, fence, bracket, observed, proof, budget)
            else:
                # Persist elapsed time under the same serialization as the
                # positive witness, independently of terminal publication.
                if link is None:
                    link = _link(fence, bracket, budget)
                checkpoint = _checkpoint(bracket, link['intent'], observed)
                if checkpoint is not None:
                    budget.reserve(2048)
                    _insert(conn, visit, _ELAPSED, _bytes(checkpoint).decode())
            budget.check()


def _confirm(conn: sqlite3.Connection, visit: dict, fence: dict, bracket: dict, observed: dict,
             proof: str, budget: _ReadBudget) -> dict:
    link = _link(fence, bracket, budget)
    raw = _bytes(_witness(fence['id'], link, bracket, observed, proof))
    budget.reserve(8192)
    _require(len(raw) <= 1024, _CONFLICT)
    return dict(receipt=_insert(conn, visit, _CONFIRMED, raw.decode()), proof=proof,
                digest=hashlib.sha256(raw).hexdigest())


def expiry_observation(conn: sqlite3.Connection, run: dict, visit: dict, budget: _ReadBudget,
                       db: object | None = None) -> tuple[dict | None, dict | None]:
    """Observe an already committed fence under the finish writer."""
    fence, bracket = _fence(conn, run, visit, run['last_event_id'], budget, recover=db is not None)
    if not bracket:  # Read-only legacy preflight or the original fence transaction.
        return None, None
    if 'confirmed' in bracket:
        return bracket['confirmed'], None
    from runtime.workflows.sequential_cancel_teardown import failure_witness
    failure = failure_witness(conn, run, visit, budget)
    last = bracket.get('elapsed')
    observed = last['observed'] if last and last['spent_us'] == _INTERVAL_US else _sample(_boot)
    if failure is None and not _due(bracket, observed):
        if db is None or visit['session_id'] is None:
            return None, None
        # Direct finish must propagate the original closure refusal. The
        # preliminary time check only allows inspection, never confirmation.
        proof = _closure_digest(conn, db, run, visit, budget)
        observed = _sample(_boot)
        if not _due(bracket, observed):
            return _confirm(conn, visit, fence, bracket, observed, proof, budget), None
    value = dict(version=1, fence=fence['id'], prior=fence['event_digest'], clock=_digest(bracket),
        uncertain=bracket['upper'] is None, observed=observed, reason=SHUTDOWN_REASON)
    if failure is not None:
        value['failure'] = failure
    return None, value


def record_expiry(conn: sqlite3.Connection, run: dict, visit: dict, observation: dict,
                  budget: _ReadBudget) -> dict:
    from runtime.workflows.sequential_engine import _engine_rows
    carrier = _engine_rows(conn, 'tasks', budget, 'id=?', (run['carrier_task_id'],), columns=('status',))
    _require(len(carrier) == 1 and carrier[0]['status'] in ('pending', 'cancelled'), _CONFLICT)
    budget.reserve(8192)
    value = dict(observation, carrier=carrier[0]['status'])
    raw = _bytes(value)
    _require(len(raw) <= 1024, _CONFLICT)
    receipt = _insert(conn, visit, _EXPIRY, raw.decode())
    if visit['session_id'] is not None:
        with closing(conn.execute(
                "SELECT 1 FROM main.audit_log INDEXED BY idx_audit_log_task_id "
                "WHERE task_id=? AND action=? LIMIT 1", (visit['task_id'], _TAKEN))) as rows:
            budget.candidate()
            if rows.fetchone() is not None:
                from runtime.workflows.sequential_run_read_set import cancellation_clock
                clock = cancellation_clock(conn)
                _require(clock.batch is None and clock.cleanup_start is None, _CONFLICT)
                clock.cleanup_start = (receipt, raw.decode())
    return dict(value, receipt=receipt)


def failure_time(conn: sqlite3.Connection, visit: dict, budget: _ReadBudget,
                 receipt: int, failure: dict) -> tuple[int, dict] | None:
    """A missing postcommit observation never authorizes an active retry."""
    budget.reserve(8192)
    with closing(conn.execute(
            "SELECT id,agent=?,CASE WHEN typeof(payload)='text' AND length(CAST(payload AS BLOB)) "
            "BETWEEN 1 AND 512 THEN payload END FROM main.audit_log INDEXED BY idx_audit_log_task_id "
            "WHERE task_id=? AND action=? LIMIT 2", (visit['principal'], visit['task_id'], _FAILURE_OBSERVED))) as rows:
        budget.candidate()
        row = rows.fetchone()
        if row is None:
            return None
        budget.candidate()
        _require(row[0] > receipt and row[1] == 1 and row[2] is not None and rows.fetchone() is None, _CONFLICT)
        value = _decode(row[2].encode(), budget)
        _require(type(value) is dict and _sample_valid(value.get('observed')), _CONFLICT)
        expected = dict(version=1, failure=receipt, digest=_digest(failure), observed=value['observed'])
        _require(row[2].encode() == _bytes(expected), _CONFLICT)
        return row[0], value['observed']


def validate_expiry(conn: sqlite3.Connection, run: dict, visit: dict, event: dict,
                    body: dict, budget: _ReadBudget, *, descriptors: dict | None = None) -> str:
    """Authenticate expiry or definitive failure and return the original carrier state."""
    from runtime.workflows.sequential_engine import _identity
    value = body.get('shutdown')
    _require(type(value) is dict and type(value.get('fence')) is str
        and type(value.get('receipt')) is int and 0 < value['receipt'] < 2**63
        and value.get('carrier') in ('cancelled', 'pending')
        and _sample_valid(value.get('observed')), _CONFLICT)
    fence, bracket = _fence(conn, run, visit, value['fence'], budget, descriptors=descriptors)
    # Late original proofs have no enclosing business replay. Verify the
    # final event against its actual predecessor before accepting that link.
    _require(type(fence['sequence']) is int and type(run['cas']) is int
        and type(body.get('sequence')) is int, _CONFLICT)
    sequence = fence['sequence'] + 1
    operation = 'cancel-finished-' + str(run['cas'] - 1)
    _require(bool(bracket) and 'confirmed' not in bracket and fence['id'] == value['fence']
        and event['id'] == run['last_event_id'] == _identity('event', run['id'], str(sequence))
        and sequence == event['sequence'] == run['event_count']
        and event['operation_key'] == operation and event['prior_digest'] == fence['event_digest']
        and event['engine_version'] == 2 and event['kind'] == 'cancellation_finished'
        and event['source_visit_id'] is None and event['source_result_id'] is None
        and body == dict(format='workflow-sequential-storage-event@2', kind=event['kind'], run_id=run['id'],
                         sequence=sequence, operation_key=operation, prior_digest=fence['event_digest'],
                         visit_id=visit['id'], shutdown=value), _CONFLICT)
    from runtime.workflows.sequential_cancel_teardown import failure_witness
    failure = failure_witness(conn, run, visit, budget)
    last = bracket.get('elapsed')
    if last:
        _require(last['receipt'] < value['receipt'] and (
            last['spent_us'] < _INTERVAL_US or last['observed'] == value['observed']), _CONFLICT)
    if failure is None or failure['receipt'] >= value['receipt']:
        # A later teardown may change custody, never the earlier business event.
        _require(_due(bracket, value['observed']), _CONFLICT)
        failure = None
    budget.reserve(16384)
    expected = dict(version=1, fence=fence['id'], prior=fence['event_digest'], clock=_digest(bracket),
        uncertain=bracket['upper'] is None, observed=value['observed'], reason=SHUTDOWN_REASON,
        carrier=value['carrier'])
    if failure is not None:
        expected['failure'] = failure
    _require(_bytes(value) == _bytes(dict(expected, receipt=value['receipt'])), _CONFLICT)
    with closing(conn.execute(
            "SELECT id,agent=?,payload=? FROM main.audit_log INDEXED BY idx_audit_log_task_id "
            "WHERE task_id=? AND action=? LIMIT 2",
            (visit['principal'], _bytes(expected).decode(), visit['task_id'], _EXPIRY))) as cursor:
        budget.candidate()
        row = cursor.fetchone()
        _require(row is not None and tuple(row) == (value['receipt'], 1, 1), _CONFLICT)
        if cursor.fetchone() is not None:
            budget.candidate()
            _require(False, _CONFLICT)
    from runtime.workflows.sequential_cancel_cleanup import history
    if failure_time(conn, visit, budget, value['receipt'], expected) is not None:
        _require(visit['session_id'] is not None and 'stop' in _link(fence, bracket, budget), _CONFLICT)
    chain = history(conn, visit, run['last_event_id'], budget)
    saved = _drain_row(conn, visit, budget)
    if saved is not None and visit['session_id'] is None:
        from runtime.workflows.sequential_cancel_prepared import drain_record
        _require(chain is None and saved[1] == drain_record(conn, run, visit, _link(fence, bracket, budget),
                                                          budget, value['receipt'], before=saved[0]), _CONFLICT)
    elif saved is not None:
        from runtime.workflows.sequential_business_hold import generic_closed_visit
        from runtime.workflows.sequential_jobs import drained_jobs
        # Replay verifies immutable originals, never live process registration.
        _require(bool(visit['session_id']), _CONFLICT)
        proof = generic_closed_visit(conn, run=run, visit=visit, budget=budget, cancellation=True)
        digest = _positive_digest(conn, run, visit, budget, proof, drained_jobs(conn, visit, budget))
        expected = _drain_record(conn, run, visit, digest, budget, chain, before=saved[0])
        _require(saved[0] > value['receipt'] and expected is not None and saved[1] == expected, _CONFLICT)
    return value['carrier']


def _drain_row(conn: sqlite3.Connection, visit: dict, budget: _ReadBudget) -> tuple[int, str] | None:
    budget.reserve(8192)
    with closing(conn.execute(
            "SELECT id,agent=?,CASE WHEN typeof(payload)='text' AND length(CAST(payload AS BLOB)) "
            "BETWEEN 1 AND 1024 THEN payload END FROM main.audit_log INDEXED BY idx_audit_log_task_id "
            "WHERE task_id=? AND action=? LIMIT 2", (visit['principal'], visit['task_id'], _DRAINED))) as rows:
        budget.candidate()
        row = rows.fetchone()
        if row is None:
            return None
        budget.candidate()
        _require(row[1] == 1 and row[2] is not None and rows.fetchone() is None, _CONFLICT)
        return row[0], row[2]


def _drain_record(conn: sqlite3.Connection, run: dict, visit: dict, proof: str, budget: _ReadBudget,
                  chain: dict | None, *, before: int = 2**63) -> str | None:
    records = _receipts(conn, visit['task_id'], budget)
    _require(_INTENT in records, _CONFLICT)
    retired = None
    if _TAKEN in records:
        if _RETURNED not in records:
            return None
        ordinal, _, raw = records[_RETURNED]
        _require(ordinal < before, _CONFLICT)
        retired = dict(receipt=ordinal, digest=hashlib.sha256(raw).hexdigest())
    budget.reserve(8192)
    value = dict(version=1, run=run['id'], visit=visit['id'], event=run['last_event_id'],
                 intent=records[_INTENT][0], retired=retired, proof=proof)
    if chain:
        _require(chain['id'] < before, _CONFLICT)
        if chain['state'] != 'returned':
            return None
        value['cleanup'] = _digest(chain)
    raw = _bytes(value)
    _require(len(raw) <= 1024, _CONFLICT)
    return raw.decode()


@contextmanager
def cleanup_writer(org: Any, run_id: str, *,
                   passive: bool = False) -> Iterator[tuple[sqlite3.Connection, dict, dict, _ReadBudget]]:
    """Active cleanup remains restricted to failed runs."""
    from runtime.workflows.sequential_engine import _engine_rows
    from runtime.workflows.sequential_run_validation import validate_selected_run_uncommitted
    with org.workflow_sequential_dispatch._writer() as conn:
        budget = validate_selected_run_uncommitted(conn, org_slug=org.slug, run_id=run_id, scope='cancel')
        with _sql_budget(conn, budget):
            runs = _engine_rows(conn, 'workflow_seq_runs', budget,
                "id=? AND org_slug=? AND engine_version=2 AND state='finished' "
                "AND (terminal_outcome='failed' OR (? AND terminal_outcome='cancelled')) "
                "AND EXISTS (SELECT 1 FROM workflow_seq_events e WHERE e.id=workflow_seq_runs.last_event_id "
                "AND e.kind='cancellation_finished')", (run_id, org.slug, passive))
            _require(len(runs) == 1, _CONFLICT)
            run = runs[0]
            # Selected replay authenticated the final event, original visit,
            # fence and business outcome in this same writer snapshot.
            visits = _engine_rows(conn, 'workflow_seq_visits', budget,
                "run_id=? AND ordinal=? AND state='cancelled' AND selected=0", (run_id, run['visit_count']))
            _require(len(visits) == 1 and (run['terminal_outcome'] == 'failed'
                     or visits[0]['session_id'] is None), _CONFLICT)
            yield conn, run, visits[0], budget


def observe_drain(org: Any, run_id: str) -> None:
    """Witness committed originals only. No grant, signal or business transition."""
    from runtime.workflows.sequential_cancel_close import ACTION
    from runtime.workflows.sequential_cancel_prepared import _RETIRED, drain_record
    from runtime.workflows.sequential_engine import _identity
    from runtime.workflows.sequential_jobs import CLOSED
    # Skip completed observations and missing originals before taking
    # the writer, including while Stop is stuck without an outer. This lookup
    # can suppress work only. A reader relying on a receipt must replay it.
    with org.db.coherent_read_view() as reader:
        lookup = _ReadBudget()
        with _sql_budget(reader, lookup), closing(reader.execute(
                "SELECT 1 FROM workflow_seq_runs r JOIN workflow_seq_visits v "
                "ON v.run_id=r.id AND v.ordinal=r.visit_count WHERE r.id=? "
                "AND NOT EXISTS (SELECT 1 FROM main.audit_log INDEXED BY idx_audit_log_task_id "
                "WHERE task_id=v.task_id AND action=?) "
                "AND ((v.session_id IS NULL AND EXISTS (SELECT 1 FROM main.audit_log INDEXED BY idx_audit_log_task_id "
                "WHERE task_id=v.task_id AND action=?) AND EXISTS (SELECT 1 FROM main.audit_log "
                "INDEXED BY idx_audit_log_task_id WHERE task_id=v.task_id AND action IN (?,?))) "
                "OR (v.session_id IS NOT NULL AND r.terminal_outcome='failed' AND (EXISTS (SELECT 1 FROM workflow_seq_evidence e "
                "WHERE e.run_id=r.id AND e.visit_id=v.id AND e.kind='outer') "
                "OR EXISTS (SELECT 1 FROM main.audit_log INDEXED BY idx_audit_log_task_id "
                "WHERE task_id=v.task_id AND action=?)))) LIMIT 1",
                (run_id, _DRAINED, _RETIRED, ACTION, _EXPIRY, CLOSED))) as rows:
            lookup.reserve(512)
            lookup.candidate()
            if rows.fetchone() is None:
                return
    with cleanup_writer(org, run_id, passive=True) as (conn, run, visit, budget):
        if _drain_row(conn, visit, budget) is not None:
            return
        if visit['session_id'] is None:
            key = _identity('event', run_id, str(run['event_count'] - 1))
            fence, bracket = _fence(conn, run, visit, key, budget)
            _require(bool(bracket) and 'confirmed' not in bracket, _CONFLICT)
            # Selected replay already authenticated the unique business receipt.
            action = ACTION if run['terminal_outcome'] == 'cancelled' else _EXPIRY
            with closing(conn.execute("SELECT id FROM main.audit_log INDEXED BY idx_audit_log_task_id "
                    "WHERE task_id=? AND action=? LIMIT 2", (visit['task_id'], action))) as rows:
                budget.reserve(1024)
                budget.candidate()
                terminal = rows.fetchone()
                _require(terminal is not None and rows.fetchone() is None, _CONFLICT)
            raw = drain_record(conn, run, visit, _link(fence, bracket, budget), budget, terminal[0])
            if raw is not None:
                _insert(conn, visit, _DRAINED, raw)
            return
        proof = _complete(conn, org.db, run, visit, budget)
        if proof is not None:
            from runtime.workflows.sequential_cancel_cleanup import history
            chain = history(conn, visit, run['last_event_id'], budget)
            raw = _drain_record(conn, run, visit, proof, budget, chain)
            if raw is not None:
                _insert(conn, visit, _DRAINED, raw)


def _released(conn: sqlite3.Connection, org_slug: str, principal: str, task_id: str,
              budget: _ReadBudget, descriptors: dict) -> bool:
    """Authenticate the original owner and the two linked cancellation events.

    A grant needs proof of release, not the definition, admission batch and
    business history of each earlier run. Never cache clearance across writes.
    """
    from runtime.infrastructure.workflow_task_ownership import selected_owner
    from runtime.workflows.sequential_business_hold import generic_closed_visit
    from runtime.workflows.sequential_engine import _engine_rows, _identity
    from runtime.workflows.sequential_history import _hashed

    # Precharge the selected mark, up to four bindings, run, task and visit.
    # The surrounding SQL meter also owns the binding view's index work.
    for _ in range(9):
        budget.candidate()
        budget.reserve(2048)
    kind, owner, state = selected_owner(conn, task_id, org_slug, targeted=True)
    if kind != 'seq_visit' or state != 'cancelled':
        return False
    visits = _engine_rows(conn, 'workflow_seq_visits', budget,
        "task_id=? AND id=? AND principal=? AND engine_version=2 AND selected=0",
        (task_id, owner, principal), descriptors=descriptors,
        columns=('id', 'run_id', 'task_id', 'principal', 'session_id',
            'assignment_id', 'assignment_generation', 'input_selection_digest', 'ordinal', 'state', 'selected'))
    _require(len(visits) == 1, _CONFLICT)
    visit = visits[0]
    if visit['session_id'] is None:
        # Never acquire bound callback content to prove that an unbound
        # preparation has none. Both automatic and human checks use these pins.
        absent = _engine_rows(conn, 'workflow_seq_visits', budget,
            'id=? AND result_id IS NULL AND result_bytes IS NULL AND result_digest IS NULL '
            'AND verified_checks_bytes IS NULL AND generic_checks_bytes IS NULL', (owner,),
            columns=('result_id', 'result_bytes', 'result_digest', 'verified_checks_bytes', 'generic_checks_bytes'),
            descriptors=descriptors)
        _require(len(absent) == 1, _CONFLICT)
        visit.update(absent[0])
    runs = _engine_rows(conn, 'workflow_seq_runs', budget,
        "id=? AND org_slug=? AND engine_version=2 AND state='finished' AND progress IS NULL "
        "AND active_visit_id IS NULL AND visit_count=? AND terminal_outcome IN ('cancelled','failed')",
        (visit['run_id'], org_slug, visit['ordinal']), descriptors=descriptors,
        columns=('id', 'org_slug', 'state', 'progress', 'definition_id', 'settings_id', 'source_principal',
            'assignment_snapshot_digest', 'visit_count', 'terminal_outcome', 'event_count', 'last_event_id',
            'cas', 'source_task_id', 'carrier_task_id'))
    _require(len(runs) == 1, _CONFLICT)
    run = runs[0]
    sequence = run['event_count']
    _require(sequence >= 3 and run['cas'] == sequence - 1
        and owner == _identity('visit', run['id'], str(visit['ordinal']))
        and run['last_event_id'] == _identity('event', run['id'], str(sequence)), _CONFLICT)
    with closing(conn.execute(
            "SELECT 1 FROM workflow_seq_visits v JOIN workflow_seq_assignments a ON v.assignment_id=a.id "
            "JOIN main.tasks t ON t.id=v.task_id WHERE v.id=? AND a.run_id=v.run_id "
            "AND a.node_id=v.node_id AND a.principal=v.principal AND a.generation=v.assignment_generation "
            "AND t.current_session_id IS v.session_id AND t.status IN ('completed','failed','cancelled')",
            (owner,))) as rows:
        budget.candidate()
        _require(rows.fetchone() is not None, _CONFLICT)
    events = _engine_rows(conn, 'workflow_seq_events', budget,
        "id=? AND run_id=? AND engine_version=2 AND kind='cancellation_finished' AND sequence=? "
        "AND source_visit_id IS NULL AND source_result_id IS NULL AND operation_key=?",
        (run['last_event_id'], run['id'], sequence, 'cancel-finished-' + str(run['cas'] - 1)),
        descriptors=descriptors)
    _require(len(events) == 1, _CONFLICT)
    event = events[0]
    body = _decode(_hashed(event['event_bytes'], event['event_digest']), budget)
    _require(type(body) is dict and body.get('visit_id') == owner and type(body.get('sequence')) is int
        and _bytes(body) == event['event_bytes'] and body.get('format') == 'workflow-sequential-storage-event@2'
        and all(body.get(k) == event[k] for k in ('run_id', 'sequence', 'operation_key', 'kind', 'prior_digest')),
        _CONFLICT)
    if run['terminal_outcome'] == 'failed':
        if _drain_row(conn, visit, budget) is None:
            return False
        validate_expiry(conn, run, visit, event, body, budget, descriptors=descriptors)
        return True
    fence, bracket = _fence(conn, run, visit, _identity('event', run['id'], str(sequence - 1)),
                            budget, descriptors=descriptors)
    _require(fence['engine_version'] == 2 and fence['sequence'] == sequence - 1
        and fence['event_digest'] == event['prior_digest'], _CONFLICT)
    from runtime.workflows.sequential_cancel_close import ACTION, validate_human_close
    confirmation = (bracket or {}).get('confirmed')
    if visit['session_id'] is None and confirmation is None:
        # Human closure alone never retires the owner. The human validator
        # authenticates the separate late drain when present.
        validate_human_close(conn, run, visit, event, body, bracket, budget)
        if bracket:
            return _drain_row(conn, visit, budget) is not None
        with closing(conn.execute("SELECT 1 FROM main.audit_log INDEXED BY idx_audit_log_task_id "
                "WHERE task_id=? AND action=? LIMIT 1", (task_id, ACTION))) as rows:
            budget.candidate()
            if rows.fetchone() is not None:
                return False
    _require((bracket is None or confirmation is not None) and _drain_row(conn, visit, budget) is None, _CONFLICT)
    with closing(conn.execute(
            "SELECT 1 FROM main.audit_log INDEXED BY idx_audit_log_task_id "
            "WHERE task_id=? AND action IN (?,?,?) LIMIT 1", (task_id, _EXPIRY, _FAILURE_OBSERVED, ACTION))) as rows:
        budget.candidate()
        _require(rows.fetchone() is None, _CONFLICT)
    closure = generic_closed_visit(conn, run=run, visit=visit, budget=budget, cancellation=True)
    expected = dict(format='workflow-sequential-storage-event@2', kind=event['kind'], run_id=run['id'],
        sequence=sequence, operation_key=event['operation_key'], prior_digest=event['prior_digest'],
        visit_id=owner, closure=closure)
    if confirmation is not None:
        expected['confirmation'] = confirmation
    else:
        # Genuine pre-clock events have neither clock nor confirmation.
        # Authenticate the actual cancellation actor and native closure,
        # not an inferred release from the absence of modern receipts.
        from runtime.workflows.sequential_cancel_legacy import _native
        from runtime.workflows.sequential_jobs import require_job_drain
        from runtime.workflows.sequential_cancel_teardown import positive_witness
        if fence['kind'] == 'cancelled':
            _native(conn, run, visit, _decode(fence['event_bytes'], budget), budget)
        require_job_drain(conn, run, visit, budget)
        if visit['session_id'] is not None:
            positive_witness(conn, run, visit, budget)
    _require(_bytes(expected) == event['event_bytes'], _CONFLICT)
    records = _receipts(conn, task_id, budget)
    return _TAKEN not in records or _RETURNED in records


def require_workspace(conn: sqlite3.Connection, org_slug: str, principal: str, budget: _ReadBudget) -> None:
    """Check the workspace shared by this org's visits for one permanent principal."""
    from runtime.workflows.sequential_cancel_close import ACTION
    from runtime.workflows.sequential_engine import SequentialRefusal

    _require(conn.in_transaction, _CONFLICT)
    # Cross-check the other direction too. A pre-clock fence or a failed
    # cancellation stripped of its audit rows must still exclude this owner.
    # Use the workspace's covering task index and the unique visit task key.
    tasks = {}
    with _sql_budget(conn, budget), closing(conn.execute(
            "SELECT CASE WHEN typeof(t.id)='text' AND length(CAST(t.id AS BLOB)) BETWEEN 1 AND 128 "
            "THEN t.id END, v.state='cancelled' AND v.selected=0 "
            "FROM main.tasks t INDEXED BY idx_cleanup_tasks_agent_created_id "
            "CROSS JOIN main.workflow_seq_visits v ON v.task_id=t.id "
            "CROSS JOIN main.workflow_seq_runs r ON r.id=v.run_id "
            "WHERE t.assigned_agent=? AND v.engine_version=2 AND ((v.selected=1 AND r.progress='cancelling') "
            "OR (v.state='cancelled' AND r.terminal_outcome='failed') "
            "OR (v.state='cancelled' AND r.terminal_outcome='cancelled' "
            "AND EXISTS (SELECT 1 FROM main.workflow_seq_events e WHERE e.id=r.last_event_id "
            "AND e.kind='cancellation_finished' AND e.operation_key=('cancel-finished-'||(r.cas-1)))))",
            (principal,))) as active:
        for task_id, cancelled in active:
            budget.reserve(1024)
            budget.candidate()
            if not cancelled:
                raise SequentialRefusal('cancellation_cleanup_pending')
            # Also require ownership when all audit hints have disappeared
            # or the audit and visit point at a different principal.
            _require(task_id is not None, _CONFLICT)
            tasks[task_id] = None
    # Look up cancellation actions, not the entire population of finished
    # runs. The human close has a different actor, so also check the owner.
    with _sql_budget(conn, budget), closing(conn.execute(
            "SELECT CASE WHEN typeof(a.task_id)='text' AND length(CAST(a.task_id AS BLOB)) "
            "BETWEEN 1 AND 128 THEN a.task_id END FROM main.audit_log a INDEXED BY idx_audit_log_action "
            "LEFT JOIN main.workflow_seq_visits v ON v.task_id=a.task_id "
            "WHERE a.action IN (?,?,?,?,?,?) AND (a.agent=? OR v.principal=?)",
            (_INTENT, _CLOCK, _TAKEN, _EXPIRY, _DRAINED, ACTION, principal, principal))) as rows:
        while True:
            budget.reserve(1024)
            row = rows.fetchone()
            if row is None:
                break
            budget.candidate()
            _require(row[0] is not None, _CONFLICT)
            tasks[row[0]] = None
    with _sql_budget(conn, budget):
        # Share only the charged column descriptors inside this read loop.
        # Reacquiring all four layouts per release can exhaust the writer's
        # row allowance on metadata alone. Never carry proofs across grants.
        descriptors: dict = {}
        for task_id in tasks:
            if not _released(conn, org_slug, principal, task_id, budget, descriptors):
                raise SequentialRefusal('cancellation_cleanup_pending')


def retain_worktree(conn: sqlite3.Connection, org_slug: str, task_id: str, deadline: float) -> bool:
    """Check the original step in the caller's current ownership snapshot.

    Refusal is never clearance. Callers keep every independent protection,
    including for non-workflow owners and worktrees without cancellation.
    """
    probe = _ReadBudget(deadline=min(deadline, time.monotonic() + 5))
    return _retained(conn, org_slug, task_id, probe)


def _retained(conn: sqlite3.Connection, org_slug: str, task_id: str, probe: _ReadBudget) -> bool:
    from runtime.workflows.sequential_run_validation import _validate_lifecycle

    _require(conn.in_transaction, _CONFLICT)
    with _sql_budget(conn, probe):
        probe.reserve(2048)
        with closing(conn.execute("SELECT 1 FROM main.sqlite_schema WHERE name='workflow_seq_visits'")) as rows:
            probe.candidate()
            if rows.fetchone() is None:
                return False
        # The native task is a unique visit key. Never walk finished runs.
        with closing(conn.execute(
                "SELECT CASE WHEN typeof(v.run_id)='text' AND length(CAST(v.run_id AS BLOB)) "
                "BETWEEN 1 AND 128 THEN v.run_id END, r.progress='cancelling', "
                "r.terminal_outcome='failed', v.session_id IS NULL, r.terminal_outcome='cancelled' "
                "FROM main.workflow_seq_visits v LEFT JOIN main.workflow_seq_runs r ON r.id=v.run_id "
                "WHERE v.task_id=? AND v.engine_version=2 AND (v.state='cancelled' OR v.selected=1) LIMIT 2",
                (task_id,))) as rows:
            probe.candidate()
            row = rows.fetchone()
            if row is None:
                # Missing or changed ownership must not orphan an intent.
                with closing(conn.execute("SELECT 1 FROM main.audit_log INDEXED BY idx_audit_log_task_id "
                        "WHERE task_id=? AND action IN (?,?,?) LIMIT 1",
                        (task_id, _INTENT, _EXPIRY, _DRAINED))) as evidence:
                    probe.candidate()
                    return evidence.fetchone() is not None
            probe.candidate()
            _require(row[0] and rows.fetchone() is None, _CONFLICT)
        run_id, cancelling, failed, unbound, cancelled = row
        if cancelling or not (failed or cancelled):
            return True
        # Selected replay checks the fence in both directions and authenticates
        # any drain against the original proof and retry chain in this snapshot.
        budget = _validate_lifecycle(conn, org_slug=org_slug, run_id=run_id, scope='cancel',
            evidence_ids=(), visit_id=None, event_id=None, budget=probe)
        with _sql_budget(conn, budget):
            if failed:
                with closing(conn.execute("SELECT 1 FROM main.audit_log INDEXED BY idx_audit_log_task_id "
                        "WHERE task_id=? AND action=? LIMIT 1", (task_id, _DRAINED))) as rows:
                    budget.candidate()
                    return rows.fetchone() is None
            # A human business close alone cannot settle native custody.
            records = _receipts(conn, task_id, budget)
            if unbound:
                from runtime.workflows.sequential_cancel_close import ACTION
                with closing(conn.execute("SELECT EXISTS(SELECT 1 FROM main.audit_log INDEXED BY idx_audit_log_task_id "
                        "WHERE task_id=? AND action=?), EXISTS(SELECT 1 FROM main.audit_log INDEXED BY idx_audit_log_task_id "
                        "WHERE task_id=? AND action=?)", (task_id, ACTION, task_id, _DRAINED))) as rows:
                    budget.candidate()
                    human, drained = rows.fetchone()
                if human:
                    return _INTENT not in records or not drained
                if _INTENT in records:
                    return _CONFIRMED not in records
            return _TAKEN in records and _RETURNED not in records
