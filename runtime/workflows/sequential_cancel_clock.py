"""One commit bracket per transaction with deferred engine-2 cancellations.

The lower bound survives loss of the synchronous post-COMMIT observation.
Neither clock observation is native shutdown evidence.
"""
from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
from pathlib import Path
import sqlite3
import time
from uuid import UUID

from runtime.workflows.sequential_history import _ReadBudget, _bytes, _decode, _require

_CLOCK = 'sequential_cancel_clock'
_INTENT = 'sequential_cancel_intent'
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
    return conn.execute('INSERT INTO main.audit_log(task_id,agent,action,payload,timestamp) VALUES (?,?,?,?,?)',
        (visit['task_id'], visit['principal'], action, payload, datetime.now(timezone.utc).isoformat())).lastrowid


@dataclass
class CancellationClock:
    conn: sqlite3.Connection
    batch: int | None = None
    anchor: str | None = None

    def link(self, run: dict, visit: dict, event: str, body: dict, budget: _ReadBudget) -> dict:
        _require(self.conn.in_transaction, _CONFLICT)
        budget.reserve(4096 + 2 * len(_bytes(body)))
        if self.batch is None:
            self.anchor = _digest([visit['task_id'], visit['principal']])
            self.batch = _insert(self.conn, visit, _CLOCK, '{}')
        value = _intent(run, visit, event, body, self.batch, self.anchor)
        intent = _insert(self.conn, visit, _INTENT, _bytes(value).decode())
        return dict(version=1, batch=self.batch, intent=intent)

    def _write(self, prior: str, value: dict) -> str:
        raw = _bytes(value).decode()
        changed = self.conn.execute('UPDATE main.audit_log SET payload=? WHERE id=? AND action=? AND payload=?',
            (raw, self.batch, _CLOCK, prior))
        _require(changed.rowcount == 1, _CONFLICT)
        return raw

    def before_commit(self) -> tuple[str, dict] | None:
        """Persist the lower bound as the writer's last transactional update."""
        if self.batch is None:
            return None
        value = dict(version=1, lower=_sample(_boot), upper=None)
        return self._write('{}', value), value

    def after_commit(self, bracket: tuple[str, dict] | None) -> None:
        """Called only by the original writer, still under Database._lock."""
        if bracket is None:
            return
        prior, value = bracket
        # Do not turn a lost second observation into a refused cancellation.
        # No recovery code may retry this CAS with its own later timestamp.
        try:
            value['upper'] = _sample(value['lower']['boot'])
            self.conn.execute('BEGIN IMMEDIATE')
            self._write(prior, value)
            self.conn.commit()
        except (sqlite3.Error, ValueError, OSError):
            self.conn.rollback()


def _read(conn: sqlite3.Connection, key: int, action: str, budget: _ReadBudget) -> tuple:
    # Qualify the same table as both writers. Withhold overlong or non-text
    # values before Python materialization, including on damaged audit rows.
    budget.reserve(8192)
    with closing(conn.execute(
        "SELECT task_id,agent,payload FROM main.audit_log WHERE id=? AND action=? "
        "AND typeof(task_id)='text' AND length(CAST(task_id AS BLOB))<=1024 "
        "AND typeof(agent)='text' AND length(CAST(agent AS BLOB))<=1024 "
        "AND typeof(payload)='text' AND length(CAST(payload AS BLOB))<=1024", (key, action))) as cursor:
        row = cursor.fetchone()
    budget.candidate()
    _require(row is not None, _CONFLICT)
    task, principal, payload = row
    return task, principal, payload.encode()


def validate_clock(conn: sqlite3.Connection, run: dict, visit: dict, event: str,
                   body: dict, budget: _ReadBudget) -> dict:
    """Authenticate addressed records in the caller's existing replay budget."""
    link = body['cancel_clock']
    _require(type(link) is dict and link.keys() == {'version', 'batch', 'intent'}
        and all(type(v) is int and 0 < v < 2**63 for v in link.values())
        and link['version'] == 1 and link['batch'] < link['intent'], _CONFLICT)
    task, principal, raw = _read(conn, link['intent'], _INTENT, budget)
    _require((task, principal) == (visit['task_id'], visit['principal']), _CONFLICT)
    anchor, agent, clock = _read(conn, link['batch'], _CLOCK, budget)
    unsigned = {k: v for k, v in body.items() if k != 'cancel_clock'}
    budget.reserve(2 * len(_bytes(unsigned)))
    _require(raw == _bytes(_intent(run, visit, event, unsigned, link['batch'], _digest([anchor, agent]))), _CONFLICT)
    if clock == b'{}':
        # Only the original uncommitted batch can still be collecting members.
        from runtime.workflows.sequential_run_read_set import cancellation_clock
        _require(cancellation_clock(conn).batch == link['batch'], _CONFLICT)
        return {}
    bracket = _decode(clock, budget)
    _require(bracket.keys() == {'version', 'lower', 'upper'} and _bytes(bracket) == clock
        and type(bracket['version']) is int and bracket['version'] == 1, _CONFLICT)
    lower, upper = bracket['lower'], bracket['upper']
    for sample in (lower,) if upper is None else (lower, upper):
        _require(type(sample) is dict and sample.keys() == {'utc_us', 'elapsed_us', 'boot'}
            and all(type(sample[k]) is int and 0 <= sample[k] < 2**63 for k in ('utc_us', 'elapsed_us'))
            and (sample['boot'] is None or (type(sample['boot']) is str and len(sample['boot']) == 32
                and all(c in '0123456789abcdef' for c in sample['boot']))), _CONFLICT)
    _require(upper is None or (upper['boot'] == lower['boot']
        and upper['elapsed_us'] >= lower['elapsed_us']), _CONFLICT)
    return bracket
