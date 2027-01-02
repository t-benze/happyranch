"""Bounded evidence for a plain delegation after workflow consumption."""
from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass, field
import hashlib
import json
import re
import sqlite3
import time
from typing import Any

from runtime.infrastructure.db import stage_lookup
from runtime.infrastructure.db.authority_policy import AuthorityPolicyMixin
from runtime.infrastructure.db.authority_v2_admission import OMISSION_KEY, _marker, _marker_matches
from runtime.infrastructure.db.authority_v2_attempts import AuthorityV2AttemptsMixin
from runtime.infrastructure.db.authority_v2_continuation import AuthorityV2ContinuationMixin
from runtime.infrastructure.db.tasks import TasksMixin, VerifiedRetry
from runtime.infrastructure.db.threads import ThreadsMixin
from runtime.models import (
    _reject_authority_policy_v2_json_constant,
    authority_policy_v2_attempt_id,
    authority_policy_v2_canonical_json_bytes,
    decode_authority_policy_v2_json,
)
from runtime.workflows.coding_authority_history import _decoded
from runtime.workflows.sequential_engine import _engine_rows
from runtime.workflows.sequential_history import _ReadBudget, _require


# One native scan. No backtracking over separators. Counting even commas
# inside strings can only send more inputs to the original strict decoder.
# Exclude escapes, inner containers and non-ASCII before allocating pairs.
_FLAT = re.compile(r'[ \t\n\r]*+\{(?:[^,{}\[\]\\]*+,){0,17}+[^,{}\[\]\\]*+\}[ \t\n\r]*+')


def _strict_object(raw: str | bytes, budget: _ReadBudget) -> dict:
    budget.reserve(512 + 24 * (len(raw) if type(raw) is bytes else len(raw.encode())))
    # The shared fallback walks pairs in Python, even on duplicate refusal.
    # Prepay one visit per possible pair, including nested objects. Colons
    # inside strings overestimate work and confer no validity.
    budget.step()
    budget.work(raw.count(b':' if type(raw) is bytes else ':'))
    value = decode_authority_policy_v2_json(raw)
    _decoded(value, budget)
    return value


def _stage_decoder(budget: _ReadBudget) -> json.JSONDecoder:
    # One scanner and hook per absence check. The decoder clears its key
    # memo between objects and never carries a decision across records.
    budget.reserve(8192)

    def distinct(pairs: list[tuple[str, object]]) -> dict:
        budget.step()
        _require(len(pairs) <= 18, 'ordinary_stage_size')
        budget.step()
        obj = dict(pairs)
        # Keys are decoded strings. Insertion loses a pair iff two names
        # compare equal, irrespective of value, including identical values.
        _require(len(obj) == len(pairs), 'ordinary_stage_duplicate')
        return obj

    return json.JSONDecoder(object_pairs_hook=distinct,
                            parse_constant=_reject_authority_policy_v2_json_constant)


def _stage(raw: str | bytes, budget: _ReadBudget, decoder: json.JSONDecoder) -> dict:
    budget.step()
    if type(raw) is not str or len(raw) > 1024 or not raw.isascii() or not _FLAT.fullmatch(raw):
        return _strict_object(raw, budget)

    # The gate excludes nested containers, escapes and non-ASCII. Each
    # additional member needs at least one comma, even on malformed input.
    # Prepay the pair list (up to 16 or 24 slots), two growing dictionaries
    # (memo and distinct), a tuple and two scalar headers per possible pair.
    # Scalar contents fit the original text. Never infer validity from size.
    budget.step()
    bound = 1 + raw.count(',')
    budget.reserve((192 if bound <= 16 else 256) + 2 * 1024 + bound * (64 + 2 * 64) + len(raw))
    value = decoder.decode(raw)
    _require(type(value) is dict, 'ordinary_stage_invalid')
    return value


def _absence(conn: sqlite3.Connection, budget: _ReadBudget, *, task_id: str, agent: str,
             session: str, result_id: int, attempt_id: str, binding_id: str) -> None:
    """Prove omission anew, including unresolved writes in this transaction."""
    _require(conn.in_transaction, 'ordinary_snapshot_required')
    _require(stage_lookup.installed(conn, budget=budget), 'ordinary_stage_unavailable')
    budget.reserve(8192 + 4 * sum(map(len, (task_id, agent, session, attempt_id, binding_id))))
    with closing(conn.cursor()) as seek:
        seek.row_factory = None
        for query, args in stage_lookup.probes(task_id, agent, session, result_id, attempt_id, binding_id):
            budget.step()
            budget.candidate()
            seek.execute(query, args)
            _require(seek.fetchone() is None, 'ordinary_stage_conflict')
    # Do not let a dangling proof disappear through an inner join. Fetch
    # only dirty IDs and their PK size headers before charging raw cells.
    query = """
        SELECT p.id, typeof(a.task_id), length(CAST(a.task_id AS BLOB)),
               typeof(a.agent), length(CAST(a.agent AS BLOB)),
               typeof(a.payload), length(CAST(a.payload AS BLOB)), length(a.payload)
        FROM main.ordinary_stage_proof AS p INDEXED BY ordinary_stage_state
        LEFT JOIN main.audit_log AS a ON a.id=p.id AND a.action='authority_policy_v2_result_stage'
        WHERE p.state=2 ORDER BY p.id
    """
    decoder = _stage_decoder(budget)
    with closing(conn.cursor()) as sizes, closing(conn.cursor()) as data:
        sizes.row_factory = data.row_factory = None
        sizes.execute(query)
        while True:
            budget.step()  # also the terminal probe
            row = sizes.fetchone()
            if row is None:
                return
            budget.candidate()
            key, tk, nt, ak, na, kind, size, chars = row
            _require(tk in ('text', 'null') and ak in ('text', 'null') and kind in ('text', 'blob')
                     and max(nt or 0, na or 0, size) <= 1048576, 'ordinary_stage_storage')
            # UTF-8 text with one byte per character is ASCII. Charge the
            # wider representation on any mismatch (including embedded NUL).
            budget.reserve(768 + 4 * ((nt or 0) + (na or 0)) + size * (1 if size == chars else 4))
            data.execute('SELECT task_id,agent,payload FROM main.audit_log WHERE id=?', (key,))
            physical_task, physical_agent, raw = data.fetchone()
            payload = _stage(raw, budget, decoder)
            budget.step()
            _require(not (
                type(payload.get('result_id')) is not int
                or payload['result_id'] == result_id
                or payload.get('attempt_id') == attempt_id
                or payload.get('binding_id') == binding_id
                or ((physical_task == task_id or payload.get('root_task_id') == task_id)
                    and (physical_agent == agent or payload.get('manager_agent') == agent)
                    and payload.get('manager_session_id') == session)
            ), 'ordinary_stage_conflict')


class _Rows(list):
    def fetchone(self):
        _require(len(self) <= 1, 'ordinary_binding_ambiguous')
        return self[0] if self else None

    def fetchall(self):
        return self


class _BindingRead(AuthorityPolicyMixin):
    """Run the original binding authenticator on guarded, charged cells.

    Restrict its read port to the native singleton and ordered history queries.
    A new query shape refuses until it has a bounded projection. Never swap
    the shared connection, change its factory or intercept another caller.
    """

    def __init__(self, db: Any, conn: sqlite3.Connection, budget: _ReadBudget):
        self._lock = db._lock
        self.connection = conn
        self.budget = budget
        self.selectors = 0

    @property
    def _conn(self):
        # The native mixins must execute through this metered reader. Avoid
        # a self-cycle that would retain the borrowed view after the proof.
        return self

    def execute(self, sql: str, args: tuple) -> _Rows:
        budget = self.budget
        budget.step()
        table, separator, clause = sql.removeprefix('SELECT * FROM ').partition(' WHERE ')
        _require(separator and sql.startswith('SELECT * FROM '), 'ordinary_binding_query')
        predicate, _, ordering = clause.partition(' ORDER BY ')
        if table in ('authority_policy_v2_activations', 'authority_policy_v2_releases',
                     'authority_policy_activations', 'authority_policy_releases') and not ordering:
            expected = 'id=?'
        elif table == 'authority_policy_v2_session_bindings' and not ordering:
            expected = 'root_task_id=? AND manager_agent=? AND manager_session_id=?'
        elif (table, ordering) in (('authority_policy_active_selector_history', 'selector_epoch'),
                                  ('authority_policy_v2_control_audit', 'id')):
            expected = 'team=?'
        elif (table, ordering) == ('authority_policy_activations', 'epoch'):
            expected = 'team=? AND epoch<=?'
        else:
            raise ValueError('ordinary_binding_query')
        _require(predicate == expected, 'ordinary_binding_query')
        rows = _Rows(_engine_rows(self.connection, table, budget, predicate, args))
        if ordering:
            budget.work(len(rows) * (1 + len(rows).bit_length()))
            rows.sort(key=lambda r: r[ordering])
        if table == 'authority_policy_active_selector_history':
            self.selectors = len(rows)
        if table == 'authority_policy_v2_control_audit':
            # Prefix membership, receipt searches and selector comparisons.
            budget.work(3 * self.selectors * (len(rows) + self.selectors))
        for row in rows:
            budget.work(4 * len(row))
            budget.reserve(1024 + 24 * sum(len(v.encode()) for v in row.values() if type(v) is str))
        return rows


class _LineageRead(_BindingRead, AuthorityV2AttemptsMixin, AuthorityV2ContinuationMixin):
    """Use native terminal receipt checks within one metered dispatch view."""

    # Only indexed predicates reached by the native receipt authenticators.
    # Reject new shapes rather than passing unbounded SQL to the connection.
    _keys = {
        'authority_policy_v2_attempts': ('root_task_id=? AND manager_agent=? AND result_id=?',
            'root_task_id=? AND manager_agent=? AND manager_session_id=? AND result_id=?'),
        'authority_policy_v2_evaluations': ('candidate_id=?',),
        'authority_policy_v2_candidates': ('result_id=?',),
        'authority_policy_v2_candidate_audit': ('candidate_id=? AND event=?',),
        'authority_policy_v2_pins': ('candidate_id=?',),
        'authority_policy_v2_continue_envelopes': ('candidate_id=?', 'envelope_id=?'),
        'authority_policy_v2_recovery_notifications': ('envelope_id=?', 'notification_id=?'),
        'authority_policy_v2_root_dispatch': ('root_task_id=?',),
        'task_completion_recoveries': ('task_id=? AND agent=?',),
        'task_results': ('id=?',),
        'tasks': ('id=?',),
    }

    def __init__(self, proof: _Dispatch):
        super().__init__(proof.db, proof.conn, proof.budget)
        self.proof = proof
        self.history: list[dict] | None = None

    def execute(self, sql: str, args: tuple) -> _Rows:
        sql = ' '.join(sql.split())
        projection, _, rest = sql.partition(' FROM ')
        table, _, predicate = rest.partition(' WHERE ')
        if table not in self._keys:
            return super().execute(sql, args)
        _require(predicate in self._keys[table] and projection in (
            'SELECT *', 'SELECT attempt_id', 'SELECT status, cancelled_at, assigned_agent, current_session_id'
        ), 'ordinary_lineage_query')
        columns = None if projection == 'SELECT *' else tuple(projection[7:].split(', '))
        rows = _Rows(self.proof.rows(table, predicate, args, columns))
        for row in rows:
            self.budget.work(4 * len(row))
            self.budget.reserve(2048 + 48 * sum(len(v.encode()) for v in row.values() if type(v) is str))
        return rows

    def get_audit_logs(self, task_id: str) -> list[dict]:
        _require(task_id == self.proof.source, 'ordinary_lineage_root')
        if self.history is None:
            rows = self.proof.rows('audit_log', 'task_id=?', (task_id,))
            for row in rows:
                if row['payload']:
                    row['payload'] = _strict_object(row['payload'], self.budget)
            # _selected_rows walks the INTEGER PRIMARY KEY (audit id) in order.
            self.history = rows
        self.budget.work(4 * len(self.history))
        return self.history


class _RetryRead(TasksMixin, ThreadsMixin):
    """Run the native cross-root verifier against this same locked snapshot.

    The two sibling queries need the pre-insertion set. In particular, a
    newly failed retry cannot have vetoed its own creation. No historical
    child, competing edge or reconciliation receipt is excluded.
    """

    def __init__(self, db: Any, conn: sqlite3.Connection, budget: _ReadBudget, allocation: tuple[str, ...]) -> None:
        self._lock = db._lock
        self.connection, self.budget, self.allocation = conn, budget, allocation
        self.evidence = hashlib.sha256()

    @property
    def _conn(self):
        return self

    def execute(self, sql, args=()):
        budget = self.budget
        budget.step()
        _require(self.connection.in_transaction and sql.startswith('SELECT '), 'ordinary_retry_view')
        if sql in ("SELECT id FROM tasks WHERE parent_task_id=? AND assigned_agent=? AND status='failed'",
                   "SELECT revisit_of_task_id FROM tasks WHERE parent_task_id=? AND revisit_of_task_id IS NOT NULL"):
            # Exclude the row that introduced the edge, never its target.
            # Apply the same predicate to the size pass and the actual read.
            budget.work(len(self.allocation))
            sql += ' AND id NOT IN (' + ','.join('?' for _ in self.allocation) + ')'
            args = (*args, *self.allocation)
        elif sql == 'SELECT * FROM tasks WHERE id=?':
            # Only identity and provenance enter this predicate, never
            # changing clocks, notes or briefs on a live source.
            sql = ('SELECT id,assigned_agent,team,status,parent_task_id,task_type,'
                   'revisit_of_task_id,dispatched_from_thread_id FROM tasks WHERE id=?')
        # Only private verifier SELECTs reach this port. Prepay the entire
        # result before copying any cells, including native JSON work. Both
        # queries run under the caller's SQL meter and absolute deadline.
        with closing(self.connection.cursor()) as cursor:
            cursor.execute(f'SELECT * FROM ({sql}) LIMIT 0', args)
            names = [col[0] for col in cursor.description]
            _require(names and all(name == '1' or name.isidentifier() for name in names),
                     'ordinary_retry_columns')
            lengths = ','.join(f'length(CAST("{name}" AS BLOB))' for name in names)
            count = 0
            for sizes in cursor.execute(f'SELECT {lengths} FROM ({sql})', args):
                budget.candidate()
                size = sum(n or 0 for n in sizes)
                budget.reserve(1024 + 256 * len(names) + 32 * size)
                budget.work(8 * len(names) + size)
                count += 1
            budget.step()
            rows = _Rows(cursor.execute(sql, args))
            _require(len(rows) == count, 'ordinary_retry_view')
        for row in rows:
            self.evidence.update(repr(tuple(row)).encode())
        return rows


@dataclass(frozen=True, repr=False)
class _Retirement:
    """Keys to check again at this action, never a saved clearance."""
    org: Any
    queue: Any
    keys: frozenset[str]
    budget: _ReadBudget

    def current(self, queue: Any) -> bool:
        try:
            self.budget.check()
            return queue is self.queue and queue.retired_available(self.org, self.keys, self.budget)
        except (ValueError, TypeError, AttributeError):
            return False


@dataclass(frozen=True, repr=False)
class Delivery:
    # A process-local correlation key. Never an admission credential.
    attachment: object
    identity: tuple
    roster: bytes
    repair: bool
    started: int = field(default_factory=time.monotonic_ns, compare=False)
    custody: _Retirement | None = field(default=None, compare=False)

    @property
    def pending_key(self):
        return self.attachment, self.identity, self.roster

    def observe(self, phase: str, reason: str, *, committed: bool = False):
        end = time.monotonic_ns()
        self.attachment._return_trace.append((self.started, phase, reason, end - self.started, committed))


def refusal(error):
    from runtime.workflows._read_exhaustion import exhausted
    if exhausted(error):
        return 'budget'
    if isinstance(error, sqlite3.Error):
        return 'database'
    return {
        'ordinary_manager_busy': 'roster',
        'ordinary_held': 'held',
        'ordinary_producer_busy': 'producer',
        'ordinary_move_busy': 'producer',
        'ordinary_tracker_busy': 'producer',
        'ordinary_child_busy': 'outstanding',
    }.get(getattr(error, 'code', None), 'owner')


@dataclass(frozen=True)
class Join:
    """A present obligation. Payment never proves release or an earlier put."""

    identity: tuple
    payments: tuple
    budget: _ReadBudget = field(compare=False, repr=False)
    authority: tuple

    @property
    def last_child(self) -> str:
        members = self.identity[14]
        return members[-1][0]


def check_omission(db: Any, task: dict, budget: _ReadBudget, *, conn: sqlite3.Connection,
                   repair=False, invocation=None, refusal_check=False, dependencies=None) -> tuple | Join | None:
    """Additional fence on an ordinary delegate, never a reason to launch."""
    from runtime.workflows.sequential_initiator import _rows

    key = task['id'], task['assigned_agent'], task['current_session_id']
    rows = _rows(conn, 'task_results', budget, 'task_id=? AND agent=? AND session_id=?', key)
    row = _one(rows, 'ordinary_result_ambiguous')
    _require((row['task_id'], row['agent'], row['session_id']) == key, 'ordinary_result_conflict')
    decision = _strict_object(row['decision_json'] or row['output_summary'], budget)
    joined = dependencies is not None and (
        decision.get('action') == 'delegate' and (decision.get('then') or decision.get('expect_verdict') is not None)
        or decision.get('action') in ('fanout', 'parallel') and task['active_fanout'] is not None)
    if not joined and (task['active_fanout'] is not None or decision.get('action') != 'delegate'
                       or decision.get('then') or decision.get('expect_verdict') is not None):
        return None  # native chains, joins and workflow decisions have their own publishers
    task_id, agent, session = key
    result_id = row['id']
    reader = _BindingRead(db, conn, budget)
    binding = reader.get_authority_policy_v2_session_binding(
        root_task_id=task_id, manager_agent=agent, manager_session_id=session)
    proof = _Dispatch(db, conn, task, budget)
    def verified():
        identity = proof.prove(row, settled=repair, invocation=invocation)
        if proof.custody is not None:
            task['custody'] = proof.custody
        return identity

    if joined:
        proof.join = dependencies
    proof.refusal_check = refusal_check
    columns = ('note', 'session_timeout_seconds')
    if joined:
        columns += ('brief',)
    source = _one(proof.rows('tasks', 'id=?', (task_id,), columns), 'ordinary_source')
    proof.task = {**task, **source}
    proof.modern = binding is not None
    conflict = ('result_id=? OR attempt_id=? OR (root_task_id=? AND manager_agent=? AND manager_session_id=?)')
    attempt_id = authority_policy_v2_attempt_id(
        manager_agent=agent, manager_session_id=session, result_id=result_id, root_task_id=task_id, team=task['team'])
    args = (result_id, attempt_id, *key)
    if binding is None:
        _require(OMISSION_KEY not in decision, 'ordinary_binding_missing')
        proof.absent('authority_policy_v2_attempts WHERE ' + conflict, *args)
        return verified()

    _require(binding.team == task['team'], 'ordinary_team')
    reader._authenticate_v2_session_binding_uncommitted(binding)
    carrier = decision['_manager_self_evaluation']
    budget.reserve(4096 + 8 * len(row['decision_json'].encode()))
    digest = hashlib.sha256(authority_policy_v2_canonical_json_bytes(carrier)).hexdigest()
    expected = _marker({**binding.model_dump(), 'binding_id': binding.binding_id, 'assessment_digest': digest})
    if OMISSION_KEY not in decision:
        attempt = _one(proof.rows('authority_policy_v2_attempts', conflict, args), 'ordinary_attempt_missing')
        proof.attempt(attempt, expected, attempt_id, row)
        return verified()
    _require(_marker_matches(decision[OMISSION_KEY], expected), 'ordinary_marker_invalid')
    proof.absent('authority_policy_v2_attempts WHERE ' + conflict, *args)
    identity = verified()
    _absence(conn, budget, task_id=task_id, agent=agent, session=session,
             result_id=result_id, attempt_id=attempt_id, binding_id=binding.binding_id)
    return identity


def _failure_note(note: str | None, launch: dict, *, envelope: bool = False) -> bool:
    """Check the writer's spelling against this view's already attributed start.

    The end dates the session but stores neither status code nor reason. Older
    Codex launches and other providers use the same legacy diagnostics.
    """
    from runtime.orchestrator.task_failure import CODEX_REASONS, codex_failure

    if not isinstance(note, str):
        return False
    if note.startswith('agent session failed ('):
        if envelope:
            return note.endswith(')')
        return re.fullmatch(r'agent session failed \(rc=(?:-?[0-9]+|\?)(?:; .+)?\)', note, re.S) is not None
    return launch.get('executor') == 'codex' and (
        note == codex_failure(None, None)
        or any(note == codex_failure(code, None) for code in CODEX_REASONS)
        or re.fullmatch(r'Codex exited with status (?:0|-?[1-9][0-9]*)', note) is not None
    )


def _one(rows: list, code: str):
    _require(len(rows) == 1, code)
    return rows[0]


@dataclass(frozen=True)
class _WorkerTurns:
    """Matched in one dispatch view. Audit and result IDs are separate clocks."""

    starts: tuple
    boundaries: tuple
    completion: int
    posts: list[dict]
    waits: tuple
    receipts: tuple


class _Dispatch:
    """One proof, inside the existing source snapshot and its finite ledger."""

    def __init__(self, db, conn, task, budget):
        self.db, self.conn, self.task, self.budget = db, conn, task, budget
        self.source, self.agent = task['id'], task['assigned_agent']
        self.org = db._task_ownership_org
        self.metadata = {}
        self.modern = False
        self.refusal_check = False
        self.recovered_child = None
        self.refused_recovery = False
        self.join = None
        self.discovery_debit = None
        self.inner_members = []
        self.source_carriers = set()
        self.recoveries = {}
        self.history = []
        self.prior_spawns = set()
        self.pending_joins = []
        self.outer_allocation: tuple[str, ...] = ()
        # Known later descendants date a target, but are not direct
        # siblings in either of the retry writer's indexed populations.
        self.nested_insertions: dict[str, int] = {}
        self.worker_turns: dict[str, _WorkerTurns] = {}
        self.joined_failures: dict[str, int] = {}
        self.open_stops: set[str] = set()
        self.stopped: set[str] = set()
        self.wait_for_stop = False
        self.exhausted: dict[str, tuple] = {}
        self.worker_policies: dict[tuple[str, str], Any] = {}
        self.prior_allocation = False
        self.source_events = []
        self.retired = {}
        self.custody = None

    def rows(self, table: str, where: str, args: tuple, columns: tuple | None = None, *,
             selected_index: str | None = None) -> list[dict]:
        from runtime.infrastructure.workflow_schema import _structure_cells
        from runtime.workflows.sequential_run_validation import _selected_rows
        if table not in self.metadata:
            self.metadata[table] = tuple(_structure_cells(self.conn, 'SELECT * FROM pragma_table_xinfo(?)',
                ('cid', 'name', 'type', 'notnull', 'dflt_value', 'pk', 'hidden'), ('cid',), self.budget, (table,)))
        metadata = self.metadata[table]
        selected = tuple(row[1] for row in metadata if row[1] != 'estimated_cost'
                         and (columns is None or row[1] in columns))
        _require(selected and (columns is None or set(selected) == set(columns)), 'ordinary_columns')
        return list(_selected_rows(self.conn, table, metadata, self.budget,
                                   columns=selected, where=where, args=args, selected_index=selected_index))

    def absent(self, query, *args):
        self.budget.step()
        with closing(self.conn.execute('SELECT 1 FROM ' + query + ' LIMIT 1', args)) as cursor:
            if cursor.fetchone() is not None:
                self.budget.candidate()
                raise ValueError('ordinary_competing_owner')

    def no_envelope(self, *, except_team: str | None = None) -> None:
        # The native no_v2 predicate is root-wide. The index starts with
        # team, so seek once per distinct team, then probe its exact pair.
        # Keep the key inside SQLite, including untrusted oversized values.
        first = """
            SELECT e.rowid, EXISTS (
                SELECT 1 FROM authority_policy_v2_continue_envelopes AS r
                INDEXED BY idx_authority_policy_v2_continue_envelopes_team_root
                WHERE r.team=e.team AND r.root_task_id=? AND r.team IS NOT ?
            )
            FROM authority_policy_v2_continue_envelopes AS e
            INDEXED BY idx_authority_policy_v2_continue_envelopes_team_root
        """
        after = " WHERE e.team > (SELECT team FROM authority_policy_v2_continue_envelopes WHERE rowid=?)"
        key = None
        with closing(self.conn.cursor()) as cursor:
            while True:
                self.budget.reserve(256)
                args = (self.source, except_team) + (() if key is None else (key,))
                cursor.execute(first + ('' if key is None else after) + ' ORDER BY e.team LIMIT 1', args)
                row = cursor.fetchone()
                if row is None:
                    return
                self.budget.candidate()
                key, found = row
                _require(not found, 'ordinary_competing_owner')

    def lineage(self, result: dict) -> tuple:
        pointers = self.rows('authority_policy_v2_root_dispatch', 'root_task_id=?', (self.source,))
        if not pointers:
            self.no_envelope()
            return ()
        pointer = _one(pointers, 'ordinary_pointer')
        team = self.task['team']
        _require(self.modern and pointer['state'] == 'retired', 'ordinary_live_generation')
        self.no_envelope(except_team=team)
        envelopes = self.rows('authority_policy_v2_continue_envelopes',
                              'team=? AND root_task_id=?', (team, self.source))
        notifications = self.rows('authority_policy_v2_recovery_notifications',
                                  'root_task_id=?', (self.source,))
        self.budget.work(8 * (len(envelopes) + len(notifications)))
        self.budget.reserve(4096 + sum(1024 + 48 * len(r['canonical_payload_json'].encode())
                                       for r in [pointer, *envelopes, *notifications]))
        by_envelope = {n['envelope_id']: n for n in notifications}
        _require(len(by_envelope) == len(notifications) == len(envelopes) and envelopes,
                 'ordinary_generation_count')
        current = _one([e for e in envelopes if e['envelope_id'] == pointer['envelope_id']],
                       'ordinary_generation_missing')
        notice = by_envelope[current['envelope_id']]
        _require(notice['notification_id'] == pointer['generation_id']
                 and all(e['manager_agent'] == self.agent and e['decision_state'] == 'applied'
                         and e['result_id'] < e['spending_result_id'] <= current['spending_result_id']
                         and e['envelope_id'] in by_envelope for e in envelopes),
                 'ordinary_generation_conflict')
        reader = _LineageRead(self)
        # With a pointer, the native predicate authenticates each attempt via
        # its envelope. Its separate pointer-absent branch alone uses attempts.
        _require(not reader._v2_root_lineage_live_uncommitted(
            root_task_id=self.source, dispatch_row=pointer, envelopes=envelopes, attempts=()),
            'ordinary_live_generation')
        if current['spending_result_id'] == result['id']:
            _require(notice['next_session_id'] == result['session_id'], 'ordinary_spending_session')
        else:
            _require(reader._v2_later_result_provenance_uncommitted(
                root_task_id=self.source, row=result, envelopes=envelopes), 'ordinary_later_result')
        return tuple((by_envelope[e['envelope_id']]['notification_id'], e['result_id'], e['spending_result_id'])
                     for e in envelopes)

    def jobs(self, task):
        # Older claims kept the last wait list. Check all active work
        # independently, including after a claim that cleared both fields.
        key = task['id']
        self.absent("jobs INDEXED BY jobs_task_id_idx WHERE task_id=? "
                    "AND status NOT IN ('completed','failed','rejected')", key)
        raw = task['blocked_on_job_ids']
        if raw is None:
            return None
        self.budget.reserve(1024 + 32 * len(raw.encode()))
        ids = _decoded(json.loads(raw), self.budget)
        _require(type(ids) is list and ids and all(type(j) is str and j for j in ids)
                 and len(ids) == len(set(ids)), 'ordinary_wait_invalid')
        self.budget.work(2 * len(ids))
        for job in ids:
            with closing(self.conn.execute('SELECT 1 FROM jobs WHERE id=? AND task_id=?', (job, key))) as cursor:
                self.budget.step()
                _require(cursor.fetchone() is not None, 'ordinary_wait_missing')
                self.budget.candidate()
        return hashlib.sha256(raw.encode()).digest()

    def attempt(self, raw, expected, attempt_id, result):
        # This branch has NO omission. Read the authoritative admitted event
        # and immutable attempt. Never treat a failed typed read as absence.
        self.budget.reserve(2048 + 24 * len(raw['canonical_payload_json'].encode()))
        attempt = self.db._authority_policy_v2_attempt_from_row(raw)
        _require(attempt.attempt_id == attempt_id and attempt.result_id == result['id']
                 and (attempt.root_task_id, attempt.manager_agent, attempt.manager_session_id)
                 == (self.source, self.agent, self.task['current_session_id'])
                 and _marker_matches(_marker(raw), expected)
                 and attempt.stage == 'admitted' and attempt.finalization_state in ('unfinalized', 'inert_closed'),
                 'ordinary_attempt_identity')
        history = self.rows('audit_log', 'task_id=?', (self.source,))
        for event in history:
            if event['payload']:
                self.budget.reserve(512 + 24 * len(event['payload'].encode()))
                event['payload'] = _decoded(json.loads(event['payload']), self.budget)
        _require(self.db._authenticate_v2_result_stage_audit_uncommitted(
            raw, 'admitted', require_finalization=True, _history=history), 'ordinary_attempt_admission')
        if attempt.finalization_state == 'inert_closed':
            from runtime.infrastructure.db.authority_v2_attempts import AUTHORITY_POLICY_V2_INERT_CLOSE_ACTION
            rows = self.rows('audit_log', "action=? AND (task_id=? OR json_extract("
                "CASE WHEN json_valid(payload) THEN payload ELSE '{}' END,'$.attempt_id')=?)",
                (AUTHORITY_POLICY_V2_INERT_CLOSE_ACTION, self.source, attempt_id))
            for row in rows:
                self.budget.reserve(2048 + 48 * len(row['payload'].encode()))
            self.budget.reserve(8192 + 32 * sum(len(v.encode()) for v in result.values() if type(v) is str))
            _require(self.db._authenticate_v2_inert_close_uncommitted(attempt), 'ordinary_inert_receipt')

    def membership(self):
        from runtime.workflows.sequential_dispatch import _evidence_id
        from runtime.workflows.sequential_engine import _identity
        from runtime.workflows.sequential_initiator import validate_source_outer
        from runtime.workflows.sequential_source_questions import RUN_COLUMNS
        wait = _identity('wait-set', self.org, self.source)
        owner = _one(self.rows('workflow_task_ownership', 'task_id=?', (self.source,)), 'ordinary_owner')
        _require((owner['version'], owner['kind'], owner['owner_id'], owner['org_slug'])
                 == (3, 'seq_source_wait_set', wait, self.org), 'ordinary_wait_set')
        members = self.rows('workflow_seq_source_memberships', 'wait_set_id=?', (wait,))
        runs = self.rows('workflow_seq_runs', 'source_task_id=?', (self.source,), RUN_COLUMNS)
        by_id = {r['id']: r for r in runs}
        _require(members and len(members) == len(by_id), 'ordinary_membership')
        keys = []
        for member in members:
            self.budget.step()
            run = by_id[member['run_id']]
            _require((run['org_slug'], run['source_principal'], run['engine_version'], run['state'],
                      run['active_visit_id'], run['source_result_id'], run['start_operation_key'])
                     == (self.org, self.agent, 2, 'finished', None,
                         member['source_result_id'], member['start_operation_key'])
                     and member['source_task_id'] == self.source, 'ordinary_unsettled')
            evidence = self.rows('workflow_seq_evidence', 'id=?', (_evidence_id(run['id'], None, 'outer'),))
            outer = _one(evidence, 'ordinary_source_release')
            _require(outer['run_id'] == run['id'], 'ordinary_release_identity')
            validate_source_outer(self.conn, run, evidence, self.budget, targeted=True)
            _require(json.loads(outer['evidence_bytes'])['positive'] is True, 'ordinary_source_failed')
            self.source_carriers.add(run['carrier_task_id'])
            keys.append((run['id'], run['cas'], outer['evidence_digest']))
        return wait, tuple(keys)

    def ancestry(self):
        """Keep the source as dispatch owner. Only Pause belongs to the root."""
        from runtime.infrastructure.workflow_task_ownership import selected_owner
        from runtime.workflows.sequential_source_questions import source_rows
        from runtime.workflows.sequential_start import _ordinary_dependencies
        from runtime.workflows.sequential_start_metadata import _json

        node = self.task
        seen = {self.source}
        path = []
        while node['parent_task_id'] is not None:
            self.budget.step()
            key = node['parent_task_id']
            _require(key not in seen and len(seen) < 20, 'ordinary_ancestry')
            seen.add(key)
            self.absent('task_pause_controls WHERE root_task_id=?', node['id'])
            self.absent('manager_supersessions WHERE predecessor_task_id=?', key)
            parent = _one(source_rows(self.conn, key, self.budget), 'ordinary_ancestry')
            _require(parent['team'] == self.task['team'] and parent['status'] == 'in_progress'
                     and parent['block_kind'] == 'delegated' and parent['task_type'] == 'task'
                     and parent['cancelled_at'] is None and parent['completed_at'] is None
                     and parent['zombie_flagged_at'] is None and parent['current_session_id']
                     and parent['assigned_agent'] == self.agent and parent['active_fanout'] is not None
                     and selected_owner(self.conn, key, self.org, targeted=True) == ('legacy', None, None),
                     'ordinary_ancestry')
            _ordinary_dependencies(parent, self.budget)
            fanout = _json(parent['active_fanout'], self.budget)
            _require(node['id'] in fanout['children_ids'], 'ordinary_ancestry')
            details = fanout.get('children_details')
            if details:
                index = fanout['children_ids'].index(node['id'])
                _require(details[index]['agent'] == node['assigned_agent'], 'ordinary_ancestry')
            self.budget.reserve(1024 + 4 * len(parent['active_fanout']))
            path.append((key, parent['current_session_id'], parent['orchestration_step_count'],
                         parent['revision_count'], hashlib.sha256(parent['active_fanout'].encode()).digest()))
            node = parent
        return node['id'], tuple(path)

    def audits(self, task_id):
        actions = ("'session_start','session_end','completion_report','orchestration_step',"
                   "'task_attribute_set','task_created','task_attachment_added'")
        if task_id != self.source:
            actions += ",'task_native_launch_boundary','task_cancelled','escalation_superseded'"
        rows = self.rows('audit_log', f"task_id=? AND action IN ({actions})",
                         (task_id,), ('id', 'agent', 'action', 'payload'))
        for row in rows:
            row['payload'] = _strict_object(row['payload'], self.budget)
        return rows

    def recovery(self, child, row, events, step):
        """Only a completed native leaf with the exact consumed recovery."""
        key, agent, sid = child['id'], child['assigned_agent'], child['current_session_id']
        code = 'ordinary_recovery'
        episode = _one(self.rows('task_completion_recoveries', 'task_id=? AND recovery_session_id=?',
                                 (key, sid)), code)
        origin = episode['origin_session_id']
        _require(row and child['status'] == 'completed' and child['completed_at']
                 and episode['state'] == 'callback_consumed' and episode['agent'] == agent
                 and episode['settled_at'] == child['completed_at']
                 and episode['accepted_result_session_id'] == sid
                 and episode['accepted_result_id'] == row['id'] and episode['provider_session_id']
                 and origin and origin != sid, code)
        self.absent('task_results WHERE task_id=? AND session_id=?', key, origin)
        self.budget.work(4 * len(events))
        original = _one([e for e in events if e['action'] == 'session_start'
                         and e['payload']['session_id'] == origin], code)
        _require(original['id'] > step, code)
        interval = [e for e in events if e['id'] >= original['id'] and e['action'] in
                    ('session_start', 'session_end', 'completion_report')]
        _require([e['action'] for e in interval] == ['session_start', 'session_end', 'session_start',
                 'session_end', 'completion_report', 'completion_report']
                 and all(e['agent'] == agent for e in interval)
                 and original['payload']['invocation_purpose'] == 'worker_execution'
                 and original['payload']['executor'] == interval[2]['payload']['executor'] == 'codex'
                 and interval[2]['payload']['session_id'] == sid
                 and interval[2]['payload']['invocation_purpose'] == 'unattributed', code)
        self.budget.reserve(2048 + 4 * sum(len(v) for v in episode.values() if type(v) is str))
        self.recovered_child = episode
        return tuple(episode.values()), tuple(e['id'] for e in interval)

    def no_launch(self, child, events, step, *, stop: int | None = None):
        """Reconstruct the pending child's native logical owner, before any SID."""
        from types import SimpleNamespace
        from runtime.models import TaskStatus
        from runtime.orchestrator.launch_refusals import _ACTION, _LIMIT

        code = 'ordinary_no_launch'
        key, agent = child['id'], child['assigned_agent']
        _require(child['status'] == ('failed' if stop is None else 'cancelled') and child['completed_at']
                 and child['current_session_id'] is None and child['orchestration_step_count'] == 0 and child['blocked_on_job_ids'] is None
                 and child['active_fanout'] is None and child['active_chain'] is None, code)
        for table in ('task_results', 'task_completion_recoveries', 'session_token_usage', 'jobs'):
            self.absent(table + ' WHERE task_id=?', key)
        self.budget.work(2 * len(events))
        _require(not any(e['action'] in ('session_start', 'session_end', 'completion_report',
                                        'orchestration_step') for e in events), code)
        self.budget.reserve(64 + 16 * len(events))
        rows = [e for e in events if e['action'] == _ACTION]
        if stop is not None and not rows:
            if self.prior_allocation:
                self.retired[key] = agent, ()
            return ()
        _require(rows and rows[0]['id'] > step and (
            len(rows) >= _LIMIT if stop is None else rows[-1]['id'] < stop), code)
        pending = SimpleNamespace(**dict(child, status=TaskStatus.PENDING))
        receipts = self.refusals(child, pending, rows, code, exhausted=stop is None)
        if self.prior_allocation:
            self.retired[key] = agent, receipts
        return receipts

    def refusals(self, child: dict, snapshot: Any, rows: list, code: str, *, exhausted: bool) -> tuple:
        from types import SimpleNamespace
        from runtime.orchestrator.launch_refusals import (
            _LIMIT, _STARTED_FIELDS, _logical_owner, validate_preparation_cause,
        )
        from runtime.workflows.coding_start_history import same

        agent = child['assigned_agent']
        _require(rows and (not exhausted or len(rows) >= _LIMIT), code)
        # Saturated histories can exceed three rows. Budget three set entries
        # and a four-field receipt per row, including container growth. The
        # strings themselves are already charged by audits().
        self.budget.reserve(8192 + 4 * len(child['brief']) + 16 * len(snapshot.blocked_on_job_ids or '')
                            + 1024 * len(rows))
        logical = _logical_owner(SimpleNamespace(task=snapshot, agent=agent, owner='ordinary', metadata={}))
        first = validate_preparation_cause(rows[0]['payload']['first_cause'])
        ids = set()
        for count, event in enumerate(rows, 1):
            payload = event['payload']
            self.budget.work(17)
            _require(event['agent'] == agent and payload['kind'] == 'refused'
                     and payload.keys() == _STARTED_FIELDS | {'first_cause', 'refusal', 'disposition'}
                     and payload['logical_owner'] == logical and type(payload['count']) is int
                     and payload['count'] == min(count, _LIMIT) and payload['disposition'] == 'bounded_admission'
                     and same(payload['first_cause'], first)
                     and validate_preparation_cause(payload['refusal'])['stage'] == 'native_admission'
                     and (count != 1 or same(payload['refusal'], first)), code)
            for field in ('attempt_id', 'invocation_id', 'session_id'):
                value = payload[field]
                pattern = r'sess-[0-9a-f]{32}' if field == 'session_id' else r'[0-9a-f]{32}'
                _require(re.fullmatch(pattern, value) and value not in ids, code)
                ids.add(value)
        _require(not exhausted or child['note'] == (
            f"launch_refused: bounded_admission; attempts={_LIMIT}; first_stage={first['stage']}; "
            "inspect task_native_launch_boundary audit and resolve preparation/storage failure "
            "before an explicit manager retry"), code)
        return tuple((e['id'], e['payload']['attempt_id'], e['payload']['invocation_id'],
                      e['payload']['session_id']) for e in rows)

    def preclaim(self, child: dict, events: list, step: int) -> tuple:
        """A selection refusal has no recovery claim. Prove the original interval."""
        code = 'ordinary_failed_session'
        _require(child['note'] in {
            'Completion recovery refused: agent selection unavailable',
            'Completion recovery refused: executor or provider changed',
            'Completion recovery refused: invalid effective model or reasoning effort',
            'Completion recovery refused: original selection unverifiable',
        } and child['blocked_on_job_ids'] is None and child['active_chain'] is None
           and child['active_fanout'] is None, code)
        proof = self.worker_history(child, events, step, None, refused=True)
        boundary = proof.boundaries[-1]
        payload = boundary['payload']
        self.refused_recovery = True
        return (proof.starts[-1]['id'], boundary['id'], payload['invocation_id'],
                payload['attempt_id'], proof.completion)

    def escalation_refusal(self, row: dict, binding: Any, receipt: dict) -> None:
        """Distinguish startup housekeeping from a second callback on a charged failure."""
        from runtime.workflows.coding_start_history import same

        code = 'ordinary_report'
        key, agent, sid = row['task_id'], row['agent'], row['session_id']
        raw = _one(self.rows('authority_policy_v2_attempts',
            'root_task_id=? AND manager_agent=? AND manager_session_id=? AND result_id=?',
            (key, agent, sid, row['id'])), code)
        self.budget.reserve(8192 + 32 * len(raw['canonical_payload_json'].encode()))
        attempt = self.db._authority_policy_v2_attempt_from_row(raw)
        _require(attempt.binding_id == binding.binding_id and attempt.team == binding.team
                 and attempt.stage == 'admitted' and attempt.finalization_state == 'owner_lost'
                 and attempt.refusal_code == 'cancelled', code)
        stage = _one(self.rows('audit_log', "task_id=? AND id>? AND action='authority_policy_v2_result_stage'",
            (key, self.discovery_debit), ('id', 'agent', 'payload'), selected_index='idx_audit_log_task_id'), code)
        _require(stage['id'] < receipt['id'] and stage['agent'] == receipt['agent'] == agent
                 and same(_strict_object(stage['payload'], self.budget),
                          self.db._v2_refusal_stage_payload(raw, None, 'cancelled', 'owner_lost'))
                 and same(receipt['payload'], self.db._v2_refusal_completion_payload(
                     attempt_row=raw, refusal_code='cancelled', recovery_session_id=None)), code)

    def report(self, task, row, events, *, manager, settled, recovered=False):
        from runtime.orchestrator.orchestrator import completion_report_from_result_row
        from runtime.workflows.coding_start_history import same
        agent, sid = task['assigned_agent'], task['current_session_id']
        _require(sid and agent, 'ordinary_result_owner')
        start = _one([r for r in events if r['action'] == 'session_start'
                      and r['payload']['session_id'] == sid], 'ordinary_start')
        live = [r for r in events if r['id'] > start['id']]
        self.budget.work(5 * len(events))
        purpose = 'manager_decision' if manager else 'unattributed' if recovered else 'worker_execution'
        _require(start['agent'] == agent and start['payload']['invocation_purpose'] == purpose
                 and not any(r['action'] == 'session_start' for r in live), 'ordinary_session')
        ends = [r for r in live if r['action'] == 'session_end']
        _require((len(ends) == 1 or not settled and not ends)
                 and all(r['agent'] == agent for r in ends), 'ordinary_session_end')
        modern = self.modern
        binding = None
        if not manager:
            binding = self.worker_policy(task, start)
            modern = binding is not None
        elif task['id'] != self.source:
            reader = _BindingRead(self.db, self.conn, self.budget)
            binding = reader.get_authority_policy_v2_session_binding(
                root_task_id=task['id'], manager_agent=agent, manager_session_id=sid)
            modern = binding is not None
            if task['status'] == 'failed':
                # Bind the current turn even without POST. A prior delegate
                # result can supply display confidence but cannot release it.
                self.legacy_binding(task['id'], agent, sid, modern)
                if binding is not None:
                    _require(binding.team == task['team'], 'ordinary_team')
                    reader._authenticate_v2_session_binding_uncommitted(binding)
                self.absent('manager_supersessions WHERE predecessor_task_id=?', task['id'])
                self.absent("tasks WHERE parent_task_id=? AND status NOT IN "
                            "('completed','failed','cancelled','superseded')", task['id'])
                self.absent("task_completion_recoveries WHERE task_id=? AND origin_session_id=?", task['id'], sid)
                _require(not recovered and not self.refused_recovery and len(ends) == 1
                         and 'session_id' not in ends[0]['payload'], 'ordinary_failed_session')
        if row is None:
            # _finish_step_return can fail an invocation without a callback.
            # A note alone never identifies its owner or proves retirement.
            _require(task['status'] == 'failed' and task['completed_at']
                     and (self.refused_recovery or _failure_note(task['note'], start['payload'], envelope=True))
                     and len(ends) == 1
                     and not any(r['action'] == 'completion_report' for r in live), 'ordinary_failed_session')
            if manager:
                self.budget.work(len(events))
                _require(task['id'] != self.source
                         and _failure_note(task['note'], start['payload'])
                         and not any(e['action'] == 'orchestration_step' and (e['id'] > start['id']
                                     or e['payload']['step_number'] == task['orchestration_step_count'])
                                     for e in events), 'ordinary_failed_session')
            return None, ends[0]['id'], start['id']
        _require((row['task_id'], row['agent'], row['session_id']) == (task['id'], agent, sid),
                 'ordinary_result_owner')
        reports = [r for r in live if r['action'] == 'completion_report']
        # Only discovery can see this post-debit refusal. The failed member
        # still has exactly one attributed POST and disallows paid recovery.
        closed = (self.discovery_debit is not None and binding is not None
                  and task['status'] == 'failed' and len(reports) == 2)
        if closed:
            self.escalation_refusal(row, binding, reports[-1])
            reports = reports[:1]
        # Only completed recovery writes both the ordinary and the
        # settlement report. A blocked recovery parks with one report.
        _require(len(reports) == (2 if recovered and row['status'] == 'completed' else 1), 'ordinary_report')
        if not manager:
            # A worker summary is a scalar, never a decision carrier. Borrow
            # the gated string for the exact audit comparison instead of
            # encoding it and passing it through model construction and dump.
            # Preserve the native NULL -> empty string projection.
            self.budget.reserve(512 + 128 * len(row))
            summary = row['output_summary']
            _require(summary is None or type(summary) is str, 'ordinary_child_summary')
            row = dict(row, output_summary=None)
        self.budget.reserve(32768 + 80 * sum(len(v.encode()) for v in row.values() if type(v) is str))
        report = completion_report_from_result_row(task['id'], row)
        if manager and task['status'] == 'failed' and report.decision is None and report.status == 'completed':
            # Malformed structured input is not absence. A parser fallback
            # can produce the very same escalation as an explicit decision.
            _require(not modern and row['decision_json'] is None and start['id'] < ends[0]['id'] < reports[0]['id'],
                     'ordinary_manager_final')
        if closed:
            _require(report.status == 'completed' and report.decision and report.decision.action == 'escalate',
                     'ordinary_report')
        expected = report.model_dump()
        if not manager:
            report.output_summary = expected['output_summary'] = summary or ''
            if not self.manager_actor(agent):
                _require(row['decision_json'] is None, 'ordinary_report_body')
            else:
                code = 'ordinary_worker_admission'
                raw = row['decision_json']
                body = {} if raw is None else _strict_object(raw, self.budget)
                _require(report.decision is None and (raw is None or set(body) == {'_manager_self_evaluation'}
                         and type(body['_manager_self_evaluation']) is dict), code)
                end = _one(ends, code)
                _require(end['id'] < reports[0]['id'], code)
                self.prior_admission(task, row, body, binding, start['id'], end['id'], code)
        if modern:
            expected.update(_result_row_id=row['id'], _result_session_id=sid)
        _decoded(expected, self.budget)
        _require(all(r['agent'] == agent and same(expected, r['payload']) for r in reports),
                 'ordinary_report_body')
        return report, reports[-1]['id'], start['id']

    def creation(self, child: dict, events: list, decision: Any, step: int, *, advanced: bool = False,
                 announcement: int | None = None, stop: int | None = None) -> None:
        from runtime.workflows.coding_start_history import same
        target = (child['id'],)
        # The allocation transaction precedes its announcement. The first
        # delegate has no announcement, so its first launch closes the interval.
        self.budget.work(len(events))
        first_launch = min((e['id'] for e in events
                            if e['action'] in ('session_start', 'task_native_launch_boundary')), default=None)
        if announcement is not None:
            _require(step < announcement and (first_launch is None or announcement < first_launch),
                     'ordinary_launch_interval')
        upper = announcement if announcement is not None else first_launch or stop

        def allocated(audit: dict) -> bool:
            return step < audit['id'] and (upper is None or audit['id'] < upper)

        _require(all(allocated(e) for e in events if e['action'] == 'task_created'), 'ordinary_override_interval')
        admitted = _one(self.rows('task_attribute_admissions', 'task_id=?', target), 'ordinary_admission')
        actor = admitted['actor_id'], admitted['actor_kind']
        _require(actor == (self.agent, 'agent') or (advanced and actor == ('daemon', 'system')
                 and 'attributes' not in decision.model_fields_set), 'ordinary_actor')
        initial = self.rows('task_attribute_initial_values', 'task_id=?', target)
        # A first edit of an unset field also has revision one. Only the
        # immutable admission events can supply the delegate's original map.
        changes = self.rows('task_attribute_value_events',
            "task_id=? AND (source='admission' OR (source='edit' AND revision=1))", target)
        audits = [r for r in events if r['action'] == 'task_attribute_set' and r['payload']['revision'] == 1]
        self.budget.work(2 * len(changes) + len(events) + len(initial))
        self.budget.reserve(512 * (len(changes) + len(initial)))
        originals = {item['definition_id']: item for item in initial}
        _require(len(initial) == sum(c['source'] == 'admission' for c in changes)
                 and len(audits) == len(changes), 'ordinary_attribute_count')
        by_definition = {r['payload']['definition_id']: r for r in audits}
        attributes = {}
        for change in changes:
            key, version = change['definition_id'], change['definition_version']
            definition = _one(self.rows('task_attribute_definition_versions', 'definition_id=? AND version=?',
                              (key, version), ('key',)), 'ordinary_attribute_definition')
            _require((change['revision'], change['old_present'], change['new_present']) == (1, 0, 1),
                     'ordinary_attribute_event')
            raw = change['new_value_json']
            self.budget.reserve(512 + 24 * len(raw.encode()))
            value = json.loads(raw)
            actor = change['actor_id']
            if change['source'] == 'admission':
                item = originals.get(key)
                _require(item and admitted['actor_kind'] == 'agent' and definition['key'] not in attributes
                         and (version, actor, change['actor_kind'], change['at'], change['note'], raw)
                         == (item['definition_version'], self.agent, 'agent', admitted['admitted_at'],
                             None, item['value_json']), 'ordinary_attribute_admission')
                attributes[definition['key']] = value
            else:
                _require(key not in originals, 'ordinary_attribute_event')
            expected = dict(definition_id=key, definition_version=version, revision=1, actor_id=actor,
                            actor_kind=change['actor_kind'], old=dict(present=False), new=dict(present=True, value=value))
            if change['note'] is not None:
                expected['note'] = change['note']
            audit = by_definition.pop(key, None)
            _require(audit and audit['id'] > step and audit['agent'] == actor
                     and (change['source'] != 'admission' or allocated(audit))
                     and same(audit['payload'], expected), 'ordinary_attribute_audit')
        _require(same(attributes, decision.attributes or {}), 'ordinary_attributes')
        links = self.rows('task_attachments', 'task_id=?', target)
        added = [r for r in events if r['action'] == 'task_attachment_added']
        _require(len(links) == len(decision.attachments or ()) == len(added), 'ordinary_attachment_count')
        for i, ref in enumerate(decision.attachments or ()):
            self.budget.work(1 + len(links) + len(added))
            link = _one([a for a in links if a['ordinal'] == i], 'ordinary_attachment')
            body = {k: link[k] for k in ('storage_key', 'display_name', 'uploaded_by', 'content_type')}
            uploader = 'orchestrator' if advanced else self.agent
            audit = added[i]
            _require(link['storage_key'] == ref.storage_key and link['uploaded_by'] == uploader
                     and (not ref.display_name or link['display_name'] == ref.display_name)
                     and allocated(audit) and audit['agent'] == uploader and same(audit['payload'], body),
                     'ordinary_attachment_link')

    def child(self, decision, step, *, settled, publishing=False):
        from runtime.infrastructure.workflow_task_ownership import selected_owner
        from runtime.orchestrator.task_selection import override_fields
        from types import SimpleNamespace
        fields = ('id', 'parent_task_id', 'task_type', 'assigned_agent', 'team', 'brief', 'session_timeout_seconds',
                  'revisit_of_task_id', 'model_override', 'reasoning_effort_override', 'override_source',
                  'current_session_id', 'status', 'completed_at', 'cancelled_at', 'created_at', 'block_kind',
                  'blocked_on_job_ids', 'orchestration_step_count', 'active_fanout', 'active_chain')
        children = self.rows('tasks', 'parent_task_id=?', (self.source,), fields, selected_index='idx_tasks_parent')
        candidates = []
        for child in children:
            self.budget.step()
            if (child['task_type'], child['assigned_agent'], child['team'], child['brief'],
                child['session_timeout_seconds'], child['revisit_of_task_id']) != (
                    'subtask', decision.agent, self.task['team'], decision.prompt or '',
                    self.task['session_timeout_seconds'], decision.revisit_of_task_id):
                continue
            events = self.audits(child['id'])
            # A durable start necessarily follows insertion. A delayed first
            # start gives no such proof, regardless of the task's timestamps.
            if self.historical(child, step, events):
                continue
            candidates.append((child, events))
        child, events = _one(candidates, 'ordinary_child_ambiguous')
        worker, key = decision.agent, child['id']
        _require(self.task['note'] == f'Delegated to {worker} (child={key})'
                 and selected_owner(self.conn, key, self.org, targeted=True) == ('legacy', None, None),
                 'ordinary_child_owner')
        changes = decision.model_dump(include={'model', 'reasoning_effort'}, exclude_unset=True)
        prior = {}
        lineage = ()
        evidence = None
        if not decision.revisit_of_task_id:
            _require(not any(c['status'] == 'failed' and c['assigned_agent'] == worker and c['id'] != key
                             for c in children), 'ordinary_retry_missing')
        if decision.revisit_of_task_id:
            prior = _one(self.rows('tasks', 'id=?', (decision.revisit_of_task_id,), fields), 'ordinary_retry')
            _require(prior['assigned_agent'] == worker and prior['team'] == child['team']
                     and prior['status'] == 'failed' and prior['id'] != key, 'ordinary_predecessor')
            lineage = (self.source,)
            if prior['parent_task_id'] != self.source:
                reader = _RetryRead(self.db, self.conn, self.budget, (key,))
                retry = reader.verify_retry_link(self.source, worker, prior['id'])
                _require(isinstance(retry, VerifiedRetry), 'ordinary_predecessor')
                lineage, evidence = retry.path, reader.evidence.digest()
        model = changes.get('model', prior.get('model_override'))
        effort = changes.get('reasoning_effort', prior.get('reasoning_effort_override'))
        source = ('manager' if changes else prior.get('override_source')) if model or effort else None
        _require((child['model_override'], child['reasoning_effort_override'], child['override_source'])
                 == (model, effort, source), 'ordinary_overrides')
        fields = override_fields(SimpleNamespace(**child))
        created = [(r['agent'], r['payload']) for r in events if r['action'] == 'task_created']
        _require(created == ([(source, fields)] if fields else []), 'ordinary_override_audit')
        stopped = child['status'] == 'cancelled'
        self.budget.work(len(events))
        controls = [e for e in events if e['action'] in ('task_cancelled', 'escalation_superseded')]
        _require(len(controls) == int(stopped), 'ordinary_stopped_member')
        self.creation(child, events, decision, step, stop=controls[0]['id'] if stopped else None)
        sid = child['current_session_id']
        _require(child['block_kind'] is None and (
            stopped and child['cancelled_at'] and child['cancelled_at'] == child['completed_at']
            and child['active_fanout'] is child['active_chain'] is None
            or not stopped and child['cancelled_at'] is None and child['status'] in (
                ('completed', 'failed') if settled else ('completed', 'failed', 'in_progress'))),
            'ordinary_child_busy')
        rows = self.rows('task_results', 'task_id=? AND session_id=?', (key, sid))
        row = _one(rows, 'ordinary_child_result') if rows else None
        failure = None
        if stopped or child['status'] == 'failed':
            reason = _one(self.rows('tasks', 'id=?', (key,), ('note',)), 'ordinary_child_reason')['note']
            _require(reason and child['completed_at'], 'ordinary_child_failure')
            self.budget.reserve(128 + len(reason.encode()))
            failure = hashlib.sha256(reason.encode()).digest()
            child['note'] = reason
        special = ()
        if stopped:
            _require(row is None, 'ordinary_stopped_member')
            special, completion = self.stopped_member(child, controls[0], events, step, row, False,
                                                        publishing=publishing)
            report = None
        elif sid is None:
            special = self.no_launch(child, events, step)
            report, completion = None, special[-1][0]
        else:
            self.budget.work(len(events))
            recovered = any(e['action'] == 'session_start' and e['payload']['session_id'] == sid
                            and e['payload']['invocation_purpose'] == 'unattributed' for e in events)
            parked = recovered and failure is not None and row and row['waiting_on_job_ids'] is not None
            if recovered and not parked:
                special = self.recovery(child, row, events, step)
            elif parked:
                special = self.park_failure(child, row, events, step)
            else:
                self.absent('task_completion_recoveries WHERE recovery_session_id=?', sid)
                if not row and failure and child['note'].startswith('Completion recovery refused:'):
                    special = self.preclaim(child, events, step)
            report, completion, start = self.report(child, row, events, manager=False,
                                                    settled=settled, recovered=recovered)
            _require(step < start < completion, 'ordinary_child_interval')
        if not stopped and sid is not None and (not recovered or parked):
            completion = self.worker_end(child, events, step, row, report, completion)
        if report is not None:
            if failure is not None:
                _require(report.status == 'blocked' and (not recovered or parked if report.waiting_on_job_ids else
                         child['note'] == 'self-blocked: ' + report.output_summary), 'ordinary_child_blocked')
            else:
                _require(report.status == 'completed', 'ordinary_child_outcome')
        # Mirror the spawn writer's accounting only. Never spend again,
        # reapply today's cap, or use creation order to identify the child.
        self.budget.work(2 * len(children))
        previous = min((c for c in children if c['id'] != key and c['status'] in ('completed', 'failed')),
                       key=lambda c: (c['created_at'], c['id']), default=None)
        delta = int(previous is not None and previous['assigned_agent'] == worker != self.agent)
        _require(self.task['revision_count'] >= delta, 'ordinary_revision')
        self.finish_history((key,), step)
        if self.history:
            special = special, tuple(self.history)
        return (key, sid, row['id'] if row else None, completion, worker, failure, delta,
                child['revisit_of_task_id'], self.jobs(child), evidence, special, lineage)

    def retired_custody(self, org: Any) -> None:
        """A debit alone never proves that its consumer returned.

        A capacity refusal precedes publication of work.invocation. Check
        both live registrations by attachment and task, including failed
        readback after a committed debit. Never wait on queue custody here.
        """
        code = 'ordinary_producer_busy'
        orch = org.orchestrator
        queue = orch._queue.join_queue()
        store = self.db._task_pause_store
        moves = orch._team_moves._reservations
        self.budget.work(len(moves) + len(self.retired))
        _require(not any(move.task_id in self.retired for move in moves.values()), code)
        for key, (agent, receipts) in self.retired.items():
            _require(not store._live_tasks.get(key) and not org.sessions.get_active(key, agent), code)
            for _, _, identity, sid in receipts:
                self.budget.work(1 + len(store._promises))
                _require(identity not in store._live and identity not in moves
                         and not any(i == identity or session == sid for i, session in store._promises), code)
        self.budget.reserve(512 + 128 * len(self.retired))
        self.custody = _Retirement(org, queue, frozenset(self.retired), self.budget)
        _require(self.custody.current(queue), code)

    def producers(self, pause, child, *, settled, invocation, closing_owners=None):
        from runtime.daemon.coding_startup_validation import reason
        bridge = self.db._workflow_continuation
        org = bridge.org
        orch = org.orchestrator
        _require(org.db is self.db and org.slug == self.org and orch._db is self.db
                 and orch._workflow_continuation.org is org and not reason(self.db), 'ordinary_attachment')
        entries = pause['journal']['entries']
        _decoded(entries, self.budget)
        if settled or invocation is not None:
            # A pre-reservation loss has no live invocation. The original
            # plain tag can be published inside its failure tail. By the
            # next admission the queue and attachment must both be clear.
            self.budget.work(len(self.exhausted))
            self.retired.update(self.exhausted)
        if invocation and invocation.join_pending:
            # Selection only. The very next read must check retirement
            # for these keys as well, before the first price.
            self.budget.work(len(invocation.join_pending))
            for work, release in invocation.join_pending:
                key = work.item[1]
                if key in self.stopped or release is None:
                    self.retired.pop(key, None)
        if self.retired:
            self.retired_custody(org)
        producers = {self.source: self.task['current_session_id'], child[0]: child[1]}
        moves = orch._team_moves
        own = None
        if self.refusal_check and not invocation.prepare_complete:
            # A pure refusal precedes the reservation and the live map.
            store = self.db._task_pause_store
            _require(invocation.orch is orch and invocation.task.id == self.source
                     and invocation.session_id != self.task['current_session_id']
                     and not invocation.reserve_entered and invocation.move_reservation is None
                     and invocation.identity not in store._live and invocation.identity not in moves._reservations
                     and (invocation.identity, invocation.session_id) not in store._promises,
                     'ordinary_preparation')
        elif invocation is not None and (invocation.commit_entered or self.refusal_check):
            from runtime.orchestrator.task_pause import fingerprint
            # The first writer requires a clean preparation. Failure accounting
            # can identify this same live owner after its own cleanup latched.
            # It cannot use that identification for launch or release.
            # Native host/provider setup may already have priced attempt zero.
            own = invocation.identity
            entry = _one([e for e in entries if e['id'] == own], 'ordinary_preparation')
            reservation = invocation.move_reservation
            store = self.db._task_pause_store
            self.budget.reserve(2048 + 4 * len(invocation.task.brief))
            _require(invocation.orch is orch and invocation.prepare_complete
                     and not invocation.admitted and not invocation.attempt_committed
                     and not invocation.commit_unknown and not invocation.launch_observed
                     and store._live.get(own) is invocation
                     and store._live_tasks.get(self.source, {}).get(own) is invocation
                     and entry['task_id'] == invocation.task.id == self.source
                     and entry['agent'] == invocation.agent == self.agent
                     and entry['session_id'] == invocation.session_id != self.task['current_session_id']
                     and entry['owner'] == invocation.owner == 'ordinary' and not entry['owner_identity']
                     and entry['generation'] == pause['generation']
                     and entry['fingerprint'] == fingerprint(invocation.task)
                     and entry['started_at'] is None and entry['captured_generation'] is None
                     and entry['retry'].get('ordinal', 0) == 0, 'ordinary_preparation')
            # Failed cleanup latches before any fallible journal write.
            _require(reservation is not None and moves._reservations.get(own) is reservation
                     and reservation.coordinator is moves and reservation.owner_id == own
                     and reservation.task_id == self.source and reservation.session_id == invocation.session_id
                     and reservation.identity.org_slug == self.org and reservation.identity.agent_id == self.agent
                     and reservation.owner_live and not reservation.possible_launch
                     and not reservation.quiescent, 'ordinary_preparation')
            clean = entry['phase'] == 'prepared' and not entry['context']
            if self.refusal_check:
                _require(clean or (reservation.cleanup_failed and entry['phase'] == 'unknown'
                                   and entry['context'] == {'execution_unknown': True}), 'ordinary_preparation')
            else:
                self.budget.work(len(reservation.repository_obligations))
                _require(clean and not invocation.unsettled and not reservation.cleanup_failed
                         and all(reservation.repository_obligations.values()), 'ordinary_preparation')
        for entry in entries:
            if entry['id'] == own:
                continue
            if closing_owners and entry['id'] in closing_owners:
                producer = closing_owners[entry['id']]
                _require(entry['task_id'] == producer.task.id and entry['agent'] == producer.agent
                         and entry['session_id'] == producer.session_id and entry['owner'] == producer.owner
                         and entry['generation'] == pause['generation']
                         and (entry['phase'] == 'result_processing' or entry['task_id'] in self.open_stops
                              and entry['phase'] == 'running')
                         and not entry['context'].get('execution_unknown')
                         and entry['context'].get('recovery_return') == producer.recovery_proof
                         and moves._reservations.get(entry['id']) is producer.move_reservation,
                         'ordinary_producer_busy')
                continue
            _require(entry['task_id'] not in self.stopped and
                     (not self.refused_recovery or entry['task_id'] != child[0]), 'ordinary_producer_busy')
            if entry['task_id'] == child[0] and self.recovered_child:
                # Zero-job handoff can run synchronously inside consumption,
                # after native cleanup but before this producer unwinds.
                episode = self.recovered_child
                proof = entry['context'].get('recovery_return')
                live = self.db._task_pause_store._live.get(entry['id'])
                move = moves._reservations.get(entry['id'])
                _require(not settled and live is not None and move is not None
                         and live.task.id == child[0] and live.agent == entry['agent'] == child[4]
                         and live.session_id == entry['session_id'] == child[1]
                         and live.owner == entry['owner'] == 'recovery'
                         and entry['phase'] == 'result_processing' and not live.unsettled
                         and not entry['context'].get('execution_unknown')
                         and move is live.move_reservation and move.owner_live and move.quiescent
                         and move.session_id == child[1] and move.task_id == child[0] and not move.cleanup_failed
                         and proof and proof == live.recovery_proof
                         and proof['origin_session_id'] == episode['origin_session_id']
                         and proof['provider_session_id'] == episode['provider_session_id']
                         and proof['recovery_session_id'] == child[1]
                         and proof['deadline_at'] == episode['expires_at'], 'ordinary_producer_busy')
                continue
            # Only the original child handoff may beat its own clean tail.
            _require(not settled and entry['phase'] != 'unknown' and not entry['context'].get('execution_unknown')
                     and entry['owner'] == 'ordinary' and entry['task_id'] in producers
                     and producers[entry['task_id']] == entry['session_id'], 'ordinary_producer_busy')
        for key, reservation in moves._reservations.items():
            self.budget.step()
            _require(not self.refused_recovery or reservation.task_id != child[0], 'ordinary_move_busy')
            if closing_owners and key in closing_owners:
                _require(reservation is closing_owners[key].move_reservation, 'ordinary_move_busy')
                continue
            if key != own and reservation.task_id in producers:
                _require(producers[reservation.task_id] and not settled and reservation.owner_live and not reservation.cleanup_failed
                         and reservation.session_id == producers[reservation.task_id], 'ordinary_move_busy')
        if child[1] is None or self.refused_recovery:
            # A refusal must not own any remaining execution.
            self.budget.work(2)
            _require(not self.db._task_pause_store._live_tasks.get(child[0])
                     and orch._sessions is org.sessions and not org.sessions.get_active(child[0], child[4]),
                     'ordinary_tracker_busy')
        if settled:
            self.budget.work(2)
            active = org.sessions.get_active(child[0], child[4])
            _require(orch._sessions is org.sessions and not org.sessions.get_active(self.source, self.agent)
                     and (not active or child[0] in self.open_stops and active == child[1]), 'ordinary_tracker_busy')
        authority = org.workflow_authority
        pointer = _one(self.rows('workflow_authority_pointers', 'namespace=?', (authority.namespace,)),
                       'ordinary_authority')
        _require(pointer['state'] == 'ready' and pointer['journal_id'], 'ordinary_authority_busy')
        self.authority = authority, authority.namespace, (pointer['current_generation'], pointer['snapshot_digest'])
        self.absent("workflow_publication_journals WHERE namespace=? AND state NOT IN ('cache_installed','aborted')",
                    authority.namespace)
        selector = self.rows('authority_policy_active_selector', 'team=?', (self.task['team'],))
        return tuple(pointer.values()), tuple(tuple(row.values()) for row in selector)

    def prior_notices(self, members: tuple, events: list, start: int) -> tuple:
        """No unread alternative and positive linkage to the earlier spend."""
        from runtime.workflows.sequential_initiator import _receipt_value
        from runtime.workflows.sequential_source_history import session_mode, validate_session

        code = 'ordinary_prior_notice'
        notices = self.rows('workflow_seq_inbox', 'initiator_task_id=?', (self.source,))
        spent = self.rows('workflow_seq_consumed_notifications', 'initiator_task_id=?', (self.source,))
        self.budget.work(len(events) + len(members) + len(notices) + len(spent))
        self.budget.reserve(512 * (len(events) + len(members) + len(notices) + len(spent)))
        starts = {e['payload']['session_id'] for e in events
                  if e['action'] == 'session_start' and e['agent'] == self.agent and e['id'] < start}
        runs = {m[0] for m in members}
        by_key = {n['notification_id']: n for n in notices}
        _require(spent and len(by_key) == len(spent) == len(notices), code)
        metadata, narrow = session_mode(self.conn, self.budget)
        history = []
        checked = {}
        for item in spent:
            sid, key = item['session_id'], item['notification_id']
            notice = by_key.pop(key)
            _require(sid in starts and notice['run_id'] in runs
                     and notice['initiator_principal'] == self.agent, code)
            if sid not in checked:
                receipt = _one(self.rows('workflow_seq_consumption_receipts', 'id=?',
                                         (item['receipt_id'],)), code)
                result = receipt['result_id']
                _require((receipt['initiator_task_id'], receipt['principal'], receipt['session_id'])
                         == (self.source, self.agent, sid), code)
                if narrow:
                    validate_session(self.conn, metadata, self.org, self.source, sid,
                                     self.budget, result_id=result)
                deliveries = self.rows('workflow_seq_inbox_deliveries',
                                       'initiator_task_id=? AND session_id=?', (self.source, sid))
                self.budget.work(len(deliveries))
                page = [d['notification_id'] for d in deliveries]
                value, body = _receipt_value(self.conn, receipt, page, self.budget)
                checked[sid] = receipt, page, body['consume_notifications'], value['action']
            receipt, page, keys, action = checked[sid]
            self.budget.work(len(page) + len(keys))
            _require(key in keys and key in page and item['receipt_id'] == receipt['id'], code)
            history.append((sid, key, receipt['id'], receipt['result_id'], receipt['receipt_digest'],
                            notice['notification_digest'], action))
        return tuple(history)

    def join_selection(self, child: dict, leg: Any, events: list, allocation: tuple[str, ...]) -> tuple:
        """Replay the first handoff against the authenticated pre-insertion population."""
        from types import SimpleNamespace
        from runtime.orchestrator.task_selection import override_fields

        predecessor = child['revisit_of_task_id']
        path = evidence = None
        prior = {}
        if allocation:
            _require(predecessor not in allocation, 'ordinary_predecessor')
            reader = _RetryRead(self.db, self.conn, self.budget, allocation)
            retry = reader.verify_retry_link(self.source, leg.agent, predecessor)
            _require(isinstance(retry, VerifiedRetry), 'ordinary_predecessor')
            path, evidence = retry.path, reader.evidence.digest()
            if predecessor is not None:
                prior = _one(self.rows('tasks', 'id=?', (predecessor,), (
                    'team', 'model_override', 'reasoning_effort_override', 'override_source')), 'ordinary_predecessor')
                _require(prior['team'] == child['team'], 'ordinary_predecessor')
        edits = leg.model_dump(include={'model', 'reasoning_effort'}, exclude_unset=True)
        model = edits.get('model', prior.get('model_override'))
        effort = edits.get('reasoning_effort', prior.get('reasoning_effort_override'))
        source = ('manager' if edits else prior.get('override_source')) if model or effort else None
        fields = override_fields(SimpleNamespace(**child))
        self.budget.work(len(events))
        _require((child['model_override'], child['reasoning_effort_override'], child['override_source'])
                 == (model, effort, source)
                 and [(r['agent'], r['payload']) for r in events if r['action'] == 'task_created']
                 == ([(source, fields)] if fields else []), 'ordinary_join_selection')
        return predecessor, path, evidence, tuple(prior.values()), model, effort, source

    def join_member(self, key: str, leg: Any, brief: str, lower: int, announcement: int | None, *,
                    advanced: bool, fanout_index: int | None = None, parent: str | None = None,
                    joined: int | None = None) -> tuple:
        from runtime.infrastructure.workflow_task_ownership import selected_owner

        code = 'ordinary_join_member'
        child = _one(self.rows('tasks', 'id=?', (key,), (
            'id', 'parent_task_id', 'task_type', 'assigned_agent', 'team', 'brief', 'session_timeout_seconds',
            'revisit_of_task_id', 'model_override', 'reasoning_effort_override', 'override_source',
            'current_session_id', 'status', 'completed_at', 'cancelled_at', 'block_kind', 'blocked_on_job_ids',
            'active_fanout', 'active_chain', 'revision_count', 'orchestration_step_count', 'note', 'final_output_dir')), code)
        sid = child['current_session_id']
        fanout = fanout_index is not None
        carrier = fanout and (bool(leg.then) or leg.expect_verdict is not None)
        manager = fanout and not carrier and child['task_type'] == 'task'
        stopped = child['status'] == 'cancelled' or fanout and child['status'] == 'superseded'
        _require(child['completed_at'] and (stopped or child['status'] in ('completed', 'failed'))
                 and child['parent_task_id'] == (parent or self.source)
                 and child['task_type'] == ('task' if manager else 'subtask')
                 and child['assigned_agent'] == leg.agent and child['team'] == self.task['team']
                 and child['session_timeout_seconds'] == self.task['session_timeout_seconds']
                 and child['brief'] == brief and child['block_kind'] is None
                 and child['cancelled_at'] == (child['completed_at'] if child['status'] == 'cancelled' else None)
                 and child['active_chain'] is child['active_fanout'] is None
                 and child['revisit_of_task_id'] == getattr(leg, 'revisit_of_task_id', None)
                 and selected_owner(self.conn, key, self.org, targeted=True) == ('legacy', None, None), code)
        events = self.audits(key)
        self.budget.work(5 * len(events))
        stops = [e for e in events if e['action'] in ('task_cancelled', 'escalation_superseded')]
        _require(len(stops) == int(stopped), code)
        # Spawn and advance precede preparation. Cancellation follows
        # any refused preparations and only closes an otherwise open interval.
        self.creation(child, events, leg, lower, advanced=advanced, announcement=announcement,
                      stop=stops[0]['id'] if stopped else None)
        after = announcement if announcement is not None else lower
        rows = self.rows('task_results', 'task_id=? AND session_id=?', (key, sid))
        result = _one(rows, code) if rows else None
        special = ()
        self.recovered_child = None
        self.refused_recovery = False
        if stopped:
            if not fanout:
                _require(result is None, code)
            special, completion = self.stopped_member(child, stops[0], events, after, result, manager,
                                                        carrier=carrier)
            report = None
        elif carrier:
            _require(sid is None and not child['orchestration_step_count']
                     and not any(e['action'] in ('session_start', 'session_end', 'completion_report',
                                                 'task_native_launch_boundary') for e in events), code)
            self.absent('task_results WHERE task_id=?', key)
            self.worker_bindings(key)
            self.absent('session_token_usage WHERE task_id=?', key)
            steps = [e for e in events if e['action'] == 'orchestration_step']
            special, completion = self.carrier(child, leg, lower, after, fanout_index, steps)
            report = None
        elif sid is None:
            special = self.no_launch(child, events, after)
            report, completion = None, special[-1][0]
            if fanout:
                self.worker_bindings(key)
                _require(not self.wait_events(key), 'ordinary_no_launch')
                self.delegated_review(child, completion, None, 'ordinary_no_launch', joined)
                if not self.prior_allocation:
                    self.exhausted[key] = leg.agent, special
        else:
            recovered = any(e['action'] == 'session_start' and e['payload']['session_id'] == sid
                            and e['payload']['invocation_purpose'] == 'unattributed' for e in events)
            parked = (recovered and not manager and child['status'] == 'failed' and result
                      and result['waiting_on_job_ids'] is not None)
            if parked:
                special = self.park_failure(child, result, events, after)
            elif recovered:
                special = self.recovery(child, result, events, after)
                self.recoveries[key] = self.recovered_child
            else:
                self.absent('task_completion_recoveries WHERE recovery_session_id=?', sid)
                if not result and (child['note'] or '').startswith('Completion recovery refused:'):
                    special = self.preclaim(child, events, after)
            report, completion, start = self.report(child, result, events, manager=manager,
                                                    settled=True, recovered=recovered)
            _require(after < start < completion, code)
            if manager and report and report.status == 'completed':
                special = self.manager_final(child, report, events, start, completion)
                completion = special[0]
            elif child['status'] == 'completed':
                _require(report and report.status == 'completed', code)
            elif report is not None:
                _require(report.status == 'blocked' and (not manager and (not recovered or parked) if report.waiting_on_job_ids
                         else child['note'] == 'self-blocked: ' + report.output_summary), code)
            if not manager and (not recovered or parked):
                completion = self.worker_end(child, events, after, result, report, completion)
        self.absent("task_completion_recoveries WHERE task_id=? AND state IN ('claimed','callback_accepted')", key)
        self.budget.reserve(8192 + 80 * sum(len(v.encode()) for v in (result or {}).values() if type(v) is str))
        digest = hashlib.sha256(json.dumps(result, sort_keys=True).encode()).digest()
        identity = (key, sid, result and result['id'], completion, leg.agent, digest, special, self.jobs(child),
                    child['completed_at'], child['revision_count'], child['orchestration_step_count'],
                    child['status'], child['note'], child['final_output_dir'], child['task_type'],
                    report.verdict if report else None)
        return report, identity, (child, leg, events)

    def stopped_member(self, child: dict, stop: dict, events: list, after: int, row: dict | None,
                       manager: bool, *, carrier=False, publishing=False) -> tuple:
        """Bind a terminal member to its own control write, never to a successful report."""
        code = 'ordinary_stopped_member'
        key, sid = child['id'], child['current_session_id']
        body = stop['payload']
        self.budget.work(4 * len(events))
        _require(after < stop['id'] and not any(e['id'] > stop['id'] and e['action'] in (
            'session_start', 'task_native_launch_boundary', 'orchestration_step') for e in events), code)
        if child['status'] == 'cancelled':
            why = body['rationale']
            _require(stop['action'] == 'task_cancelled' and stop['agent'] and set(body) == {'rationale', 'cascade'}
                     and type(why) is str and type(body['cascade']) is bool
                     and child['note'] == f"cancelled by {stop['agent']}" + (f': {why}' if why else ''), code)
        else:
            target, suffix = body['successor_root'], body['founder_note']
            _require(stop['action'] == 'escalation_superseded' and stop['agent'] == 'founder'
                     and set(body) == {'successor_root', 'founder_note', 'prior_block_kind', 'actor', 'thread_id'}
                     and type(body['actor']) is str and body['actor'] and type(suffix) in (str, type(None))
                     and (body['thread_id'] is None or type(body['thread_id']) is str)
                     and body['prior_block_kind'] in ('delegated', 'escalated')
                     and type(target) is str and target not in (key, self.source)
                     and child['note'] == f'Resolved: superseded by continuation {target}' + (
                         f' — {suffix}' if suffix else ''), code)
            _one(self.rows('tasks', 'id=?', (target,), ('id',)), code)
        self.absent("tasks WHERE parent_task_id=? AND status NOT IN ('completed','failed','cancelled','superseded')",
                    key)
        special = stop['action'], stop['agent'], tuple(sorted(body.items()))
        if sid is None:
            if not carrier and child['status'] == 'cancelled':
                receipts = self.no_launch(child, events, after, stop=stop['id'])
                self.worker_bindings(key)
                _require(not self.wait_events(key), code)
                special = (*special, receipts)
                if not publishing:
                    self.stopped.add(key)
                    self.retired[key] = child['assigned_agent'], receipts
            else:
                self.absent('task_results WHERE task_id=?', key)
                _require(not any(e['action'] in ('session_start', 'session_end', 'completion_report',
                                                 'orchestration_step') for e in events), code)
        elif row is not None:
            _, completion, start = self.report(child, row, events, manager=manager, settled=True)
            _require(after < start < completion < stop['id'], code)
        else:
            # A cancelled executor can close without ever reporting.
            start = _one([e for e in events if e['action'] == 'session_start'
                          and e['payload']['session_id'] == sid], code)
            tail = [e for e in events if e['id'] > start['id'] and e['action'] in (
                'session_start', 'session_end', 'completion_report')]
            _require(child['status'] == 'cancelled' and after < start['id'] < stop['id']
                     and start['payload']['invocation_purpose'] == ('manager_decision' if manager else 'worker_execution')
                     and start['agent'] == child['assigned_agent'], code)
            if tail:
                end = _one(tail, code)
                _require(end['action'] == 'session_end' and end['agent'] == start['agent']
                         and (manager or end['id'] > stop['id']), code)
            else:
                _require(not manager and (publishing or self.wait_for_stop), code)
                self.open_stops.add(key)
            if not manager:
                proof = self.worker_history(child, events, after, None)
                _require(proof.boundaries[-1]['id'] < stop['id'], code)
                special = (*special, proof.receipts, proof.waits)
                if not publishing:
                    self.stopped.add(key)
                    self.retired[key] = child['assigned_agent'], proof.receipts
        return special, stop['id']

    def manager_final(self, child: dict, report: Any, events: list, start: int, completion: int) -> tuple:
        from runtime.orchestrator.orchestrator import Orchestrator
        from runtime.workflows.coding_start_history import same

        # An earlier delegation, even with a completed callback, isn't a
        # terminal manager decision. Match only the applied final step.
        code = 'ordinary_manager_final'
        if child['status'] == 'failed' and report.decision is None:
            from runtime.models import NextStep
            decision = NextStep(**_strict_object(report.output_summary.strip(), self.budget))
        else:
            decision = Orchestrator._parse_next_step(None, report)
        self.budget.work(2 * len(events))
        n = child['orchestration_step_count']
        final = _one([e for e in events if e['action'] == 'orchestration_step'
                      and (e['id'] > start or e['payload']['step_number'] == n)], code)
        _require(final['id'] > completion and final['agent'] == 'orchestrator'
                 and same(final['payload'], dict(step_number=child['orchestration_step_count'],
                                                  decision=decision.model_dump(exclude_none=True))), code)
        if child['status'] == 'completed':
            _require(decision.action == 'done' and child['note'] == (decision.summary or report.output_summary)
                     and child['final_output_dir'] == report.output_dir, code)
            self.absent("tasks WHERE parent_task_id=? AND status NOT IN ('completed','failed','cancelled','superseded')",
                        child['id'])
        else:
            _require(child['status'] == 'failed' and decision.action in ('escalate', 'supersede')
                     and any(e['action'] == 'session_end' and start < e['id'] < completion for e in events), code)
            note = (f"non-root escalation requested ({decision.reason or 'Escalated'}); routed to parent"
                    if decision.action == 'escalate' else f"manager supersede refused: non-root task {child['id']}")
            _require(child['note'] == note, code)
        return final['id'], child['task_type']

    def allocation_turn(self, start: dict, end: int, allocation: dict | None, source: list, *,
                        wait: tuple | None = None) -> tuple:
        """Authenticate this session before interpreting its applied decision or park."""
        code = 'ordinary_history'
        self.budget.work(3 * len(source))
        self.budget.reserve(512 + 32 * len(source))
        session = start['payload']['session_id']
        result = _one(self.rows('task_results', 'task_id=? AND session_id=?', (self.source, session),
                                selected_index='idx_cleanup_results_task_agent_id'), code)
        interval = [e for e in source if start['id'] <= e['id'] < end]
        stream = [e for e in interval if e['action'] in (
            'session_start', 'session_end', 'completion_report', 'orchestration_step')]
        actions = ['session_start', 'session_end', 'completion_report']
        if allocation is not None:
            actions.append('orchestration_step')
        _require([e['action'] for e in stream] == actions and 'session_id' not in stream[1]['payload'], code)
        reader = _BindingRead(self.db, self.conn, self.budget)
        binding = reader.get_authority_policy_v2_session_binding(
            root_task_id=self.source, manager_agent=self.agent, manager_session_id=session)
        self.modern = binding is not None
        self.legacy_binding(self.source, self.agent, session, self.modern)
        if binding is not None:
            _require(binding.team == self.task['team'], code)
            reader._authenticate_v2_session_binding_uncommitted(binding)
        turn = dict(self.task, current_session_id=session, status='in_progress')
        report, completion, _ = self.report(turn, result, interval, manager=True, settled=True)
        if allocation is None:
            _require(wait is not None and report.status == 'blocked', code)
            audits, known_jobs = wait
            receipt = self.feedback_wait(turn, result, report, binding, audits, start['id'], completion, end, known_jobs)
            return session, result, receipt
        lower, n = allocation['id'], allocation['payload']['step_number']
        _require(stream[-1]['id'] == lower and result['waiting_on_job_ids'] is None
                 and (result['decision_json'] is None or report.decision is not None), code)
        from runtime.orchestrator.orchestrator import Orchestrator
        from runtime.workflows.coding_start_history import same
        decision = Orchestrator._parse_next_step(None, report)
        _require(report.status == 'completed' and completion < lower and same(allocation['payload'],
                 dict(step_number=n, decision=decision.model_dump(exclude_none=True))), code)
        body = _strict_object(result['decision_json'], self.budget) if result['decision_json'] is not None else {}
        if decision.action in ('delegate', 'fanout'):
            for logged in (stream[2]['payload']['decision'], allocation['payload']['decision']):
                if logged is not None:
                    self.attribute_order(decision, logged)
        self.prior_admission(turn, result, body, binding, start['id'], completion, code)
        return session, result, decision

    def historical(self, child: dict, step: int, events: list | None = None) -> bool:
        """A start proves insertion. A never-started task needs its earlier allocation and terminal write."""
        from runtime.orchestrator.run_step import TERMINAL_STATES

        key = child['id']
        sid = child['current_session_id']
        if child['status'] not in TERMINAL_STATES:
            return False
        if sid:
            if events is None:
                events = self.rows('audit_log', "task_id=? AND action='session_start' AND id<?", (key, step),
                                   ('id', 'agent', 'action', 'payload'), selected_index='idx_audit_log_task_id')
                for event in events:
                    event['payload'] = _strict_object(event['payload'], self.budget)
            self.budget.work(len(events))
            return any(e['action'] == 'session_start' and e['id'] < step and e['agent'] == child['assigned_agent']
                       and e['payload']['session_id'] == sid and e['payload']['invocation_purpose'] in (
                           'worker_execution', 'manager_decision', 'unattributed') for e in events)
        events = self.audits(key) if events is None else events
        self.budget.work(len(events))
        controls = [e['id'] for e in events if e['action'] in ('task_cancelled', 'task_native_launch_boundary')]
        if controls and controls[-1] >= step:
            return False
        # A control closes an interval, but says nothing about who opened
        # it. A pending ordinary worker and a passive carrier can both
        # belong to the same earlier batch.
        code = 'ordinary_history'
        rows = self.rows('audit_log', "task_id=? AND action='fanout_spawned'", (self.source,),
                         ('id', 'agent', 'payload'), selected_index='idx_audit_log_task_id')
        spawns = []
        slots = {}
        for row in rows:
            body = row['payload'] = _strict_object(row['payload'], self.budget)
            _require(type(body['children_ids']) is list, code)
            self.budget.work(3 * len(body['children_ids']))
            self.budget.reserve(128 * len(body['children_ids']))
            for slot in body['children_ids']:
                _require(type(slot) is str and slot not in slots, code)
                slots[slot] = row['id']
            if key in body['children_ids']:
                spawns.append(row)
        if not spawns and not controls:
            return False
        spawn = _one(spawns, code) if spawns else None
        marker = spawn['id'] if spawn else controls[0]
        # Anchor the suffix once, at the earliest unlaunched slot. The
        # remaining batches (including a later passive slot or control)
        # must be assigned before finish_history can accept any of them.
        children = self.rows('tasks', 'parent_task_id=?', (self.source,), ('id', 'current_session_id'),
                             selected_index='idx_tasks_parent')
        self.budget.work(len(children) + len(rows))
        self.budget.reserve(128 * len(children))
        passive = {row['id'] for row in children if not row['current_session_id']}
        for earlier in rows:
            if earlier['id'] >= marker:
                break
            first = next((cid for cid in earlier['payload']['children_ids'] if cid in passive), None)
            if first is not None:
                spawn, key, marker = earlier, first, earlier['id']
                break
        if spawn and marker in self.prior_spawns:
            return True
        # Keep the previous claim separate. In particular its pipeline
        # members must not become producers or a new join on this turn.
        previous = _Dispatch(self.db, self.conn, self.task, self.budget)
        previous.prior_allocation = True
        source = self.source_events
        self.budget.work(5 * len(source))
        before = [e for e in source if e['id'] < marker and e['action'] == 'orchestration_step']
        starts = [e for e in source if e['id'] < marker and e['action'] == 'session_start']
        following = [e for e in source if marker < e['id'] <= step and e['action'] == 'session_start']
        _require(before and starts and following, code)
        allocation, start, end = before[-1], starts[-1], following[0]['id']
        lower = allocation['id']
        n = allocation['payload']['step_number']
        _require(start['id'] < lower < marker < end < step and allocation['agent'] == 'orchestrator'
                 and type(n) is int and 0 < n < self.task['orchestration_step_count']
                 and following[0]['agent'] == self.agent
                 and following[0]['payload']['invocation_purpose'] == 'manager_decision', code)
        session, result, decision = previous.allocation_turn(start, end, allocation, source)
        if spawn is None:
            _require(decision.action == 'delegate' and controls[-1] < end, code)
            changes = self.rows('audit_log', "task_id=? AND id>? AND id<? AND action IN "
                                "('chain_auto_advance','fanout_spawned','fanout_join')",
                                (self.source, lower, end), ('id', 'agent', 'action', 'payload'),
                                selected_index='idx_audit_log_task_id')
            for change in changes:
                change['payload'] = _strict_object(change['payload'], self.budget)
            first = changes[0]['payload']['triggering_child_id'] if changes else key
            members, selections, policy, action = previous.chain_members(decision, lower, changes, first)
            _require(action is None and members[-1][0] == key and members[-1][3] == controls[-1], code)
            proof = (tuple(members), policy, tuple(previous.join_selection(*sel, ()) for sel in selections[1:]))
        else:
            joined, members, selections = previous.past_members(decision, lower, spawn, end, key)
        # Exclude this batch and later allocations from BOTH retry queries.
        # Only positively earlier direct children can constrain this dispatch.
        excluded = []
        for row in children:
            self.budget.step()
            if row['id'] in self.source_carriers:
                continue
            prior = self.rows('audit_log', "task_id=? AND id<? AND action IN "
                              "('session_start','task_cancelled','task_native_launch_boundary')",
                              (row['id'], lower), ('id',), selected_index='idx_audit_log_task_id')
            if not prior:
                _require(slots.get(row['id'], lower) >= lower, code)
                excluded.append(row['id'])
        if spawn is None:
            selected = (previous.join_selection(*selections[0], tuple(excluded)),)
            self.retired.update(previous.retired)
            self.history.append((lower, result['id'], session, end, proof, selected))
        else:
            # Membership and terminal intervals are independent of the
            # rendered join. Finish it only after identifying this dispatch.
            origin = lower, result['id'], session, end
            self.pending_joins.append((previous, origin, n, decision, spawn, joined, members, selections,
                                       tuple(excluded)))
            self.prior_spawns.add(marker)
        return True

    def earlier_corrections(self, number: int, result: int, end: int) -> tuple:
        """Authenticate pre-join opportunities on the source, independently of the later suffix."""
        code = 'ordinary_feedback_pair'
        source = self.source_events
        self.budget.work(3 * len(source))
        self.budget.reserve(512 + 64 * len(source))
        steps = [e for e in source if e['id'] < end and e['action'] == 'orchestration_step']
        marked = [e for e in steps if 'attachment_correction' in e['payload']]
        self.budget.work(len(steps))
        _require(len(marked) <= 2 and all(
            'attachment_correction' in e['payload'] or e['payload']['decision']['action'] != 'feedback'
            or not e['payload']['decision']['reason'].startswith('Invalid initial decision attachments: ')
            for e in steps), code)
        if not marked:
            return ()
        starts = [e for e in source if e['id'] < end and e['action'] == 'session_start']
        _require(len(starts) == number, code)
        posts = self.rows('task_results', 'task_id=? AND id<?', (self.source, result),
                          ('id', 'session_id'), selected_index='idx_cleanup_results_task_agent_id')
        children = self.rows('tasks', 'parent_task_id=?', (self.source,), ('id',), selected_index='idx_tasks_parent')
        proof = []
        last_step = last_result = 0
        for feedback in marked:
            n = feedback['payload']['step_number']
            _require(type(n) is int and last_step < n < number, code)
            begin, following = starts[n - 1], starts[n]['id']
            self.budget.work(3 * len(steps) + len(posts) + len(source))
            self.budget.reserve(2048 + 32 * (len(steps) + len(posts)))
            pair = [e for e in steps if e['payload']['step_number'] == n]
            _require(len(pair) == 2 and pair[-1] is feedback and begin['id'] < pair[0]['id'] < feedback['id'] < following
                     and pair[0]['agent'] == 'orchestrator' and type(pair[0]['payload']['step_number']) is int
                     and not any(feedback['id'] < e['id'] < following and e['action'] in
                                 ('completion_report', 'session_end', 'orchestration_step') for e in source), code)
            prior = _Dispatch(self.db, self.conn, self.task, self.budget)
            sid, post, decision = prior.allocation_turn(begin, feedback['id'], pair[0], source)
            pos = _one([i for i, p in enumerate(posts) if p['id'] == post['id']], code)
            _require(last_result < post['id'] and pos + 1 < len(posts)
                     and (posts[pos + 2]['session_id'] if pos + 2 < len(posts) else
                          starts[-1]['payload']['session_id']) == starts[n]['payload']['session_id'], code)
            row = _one(self.rows('task_results', 'id=?', (posts[pos + 1]['id'],)), code)
            reason = self.feedback_result(row, post, self.agent)
            marker = self.attachment_marker(feedback, post, row, decision, n, len(proof) + 1, reason)
            # Earlier children are outside allocation_batches. Neither a
            # committed insertion nor a chain/fanout effect belongs here.
            self.absent("audit_log INDEXED BY idx_audit_log_task_id WHERE task_id=? AND id>? AND id<? "
                        "AND action IN ('chain_auto_advance','fanout_spawned','fanout_join',"
                        "'task_blocked_on_jobs','task_resumed_from_jobs')", self.source, begin['id'], following)
            for child in children:
                self.absent("audit_log INDEXED BY idx_audit_log_task_id WHERE task_id=? AND id>? AND id<? "
                            "AND action IN ('session_start','task_created','task_native_launch_boundary','task_cancelled')",
                            child['id'], begin['id'], following)
            last_step, last_result = n, row['id']
            proof.append((sid, pair[0]['id'], marker, reason))
        return tuple(proof)

    def later_allocations(self, origin: tuple, number: int, current: tuple[str, ...], step: int,
                          population: tuple[str, ...]) -> tuple:
        """Match each later allocation before using it to date a lookup in the joined batch."""
        from runtime.workflows.coding_start_history import same

        code = 'ordinary_history'
        _, result, session, end = origin
        starts = [e for e in self.source_events if e['action'] == 'session_start' and e['id'] >= end]
        self.budget.work(4 * len(starts) + 3 * len(population) + len(current))
        self.budget.reserve(1024 * (1 + len(starts)) + 384 * len(population))
        active = set(current)
        remaining = set(population) - active
        _require(starts and starts[0]['id'] == end and starts[-1]['id'] < step
                 and number + len(starts) == self.task['orchestration_step_count']
                 and starts[-1]['payload']['session_id'] == self.task['current_session_id']
                 and len({session, *(e['payload']['session_id'] for e in starts)}) == 1 + len(starts)
                 and len(active) == len(current) and active <= set(population), code)
        prefix = self.earlier_corrections(number, result, end)
        marked = len(prefix)
        if len(starts) == 1:
            _require(not remaining, code)
            following = _one(self.rows('task_results', 'task_id=? AND session_id=?',
                (self.source, self.task['current_session_id']), ('id',)), code)
            return prefix, following['id']
        # Session starts bound audits. A manager POST or a system row
        # independently bounds child results in the other stream.
        posts = self.rows('task_results', 'task_id=? AND id>?', (self.source, result),
                          ('id', 'session_id'), selected_index='idx_cleanup_results_task_agent_id')
        intervals, waits, known_jobs = [], [], set()
        wait_events = self.rows('audit_log', "task_id=? AND id>=? AND action IN "
                                "('task_blocked_on_jobs','task_resumed_from_jobs')",
                                (self.source, end), ('id', 'action', 'agent', 'payload'),
                                selected_index='idx_audit_log_task_id')
        pos = 0
        for index, following in enumerate(starts[1:]):
            begin = starts[index]
            self.budget.work(2 * len(self.source_events) + len(population))
            self.budget.reserve(1024 + 32 * len(self.source_events))
            upper = following['id']
            events = [e for e in self.source_events if begin['id'] < e['id'] < upper]
            steps = [e for e in events if e['action'] == 'orchestration_step']
            _require(len(steps) <= 2 and pos < len(posts), code)
            prior = _Dispatch(self.db, self.conn, self.task, self.budget)
            if not steps:
                offset = 2 * len(waits)
                sid, post, receipt = prior.allocation_turn(begin, upper, None, self.source_events,
                    wait=(wait_events[offset:offset + 2], known_jobs))
                _require(post['id'] == posts[pos]['id'], code)
                waits.append(receipt)
                pos += 1
                continue
            action = steps[0]
            lower = action['id']
            n = number + index + 1
            _require(action['agent'] == 'orchestrator' and type(action['payload']['step_number']) is int
                     and action['payload']['step_number'] == n, code)
            feedback = steps[1] if len(steps) == 2 else None
            bound = feedback['id'] if feedback else upper
            sid, post, decision = prior.allocation_turn(begin, bound, action, self.source_events)
            _require(post['id'] == posts[pos]['id'] and decision.action in ('delegate', 'fanout'), code)
            pos += 1
            _require(pos < len(posts), code)
            limit = posts[pos]['id']
            if feedback:
                _require(not any(e['id'] > bound and e['action'] in ('session_end', 'completion_report')
                                 for e in events), code)
                row = _one(self.rows('task_results', 'id=?', (limit,)), code)
                reason = self.feedback_result(row, post, self.agent)
                if 'attachment_correction' in feedback['payload']:
                    marked += 1
                    self.attachment_marker(feedback, post, row, decision, n, marked, reason)
                else:
                    expected = dict(step_number=n, decision=dict(action='feedback', reason=reason))
                    _require(feedback['agent'] == 'orchestrator' and same(feedback['payload'], expected),
                             'ordinary_feedback_pair')
                pos += 1
            turn = dict(self.task, current_session_id=sid, orchestration_step_count=n)
            intervals.append((turn, decision, lower, post['id'], bound, limit, feedback))
        _require(pos + 1 == len(posts) and posts[pos]['session_id'] == self.task['current_session_id'], code)
        _require(len(wait_events) == 2 * len(waits), 'ordinary_feedback_wait')
        if waits:
            self.wait_residue(self.task, waits)
        batches = self.allocation_batches(self.source, remaining, intervals, end, starts[-1]['id'])
        later = current
        rejections = []
        proof = []
        for interval, batch in reversed(list(zip(intervals, batches, strict=True))):
            turn, _, lower, accepted, *_ = interval
            self.budget.work(1 + len(later))
            self.budget.reserve(512 + 32 * len(later))
            evidence = self.allocation_outcome(*interval, batch, later, rejections)
            later = tuple(m[0] for m in evidence[0]) + later
            proof.append((turn['current_session_id'], accepted, lower, evidence))
        self.check_rejections(rejections)
        suffix = tuple(reversed(proof)), tuple(waits)
        return ((*suffix, prefix) if prefix else suffix), posts[0]['id']

    def allocation_batches(self, key: str, population: set[str], intervals: list,
                           begin: int, end: int) -> list:
        """Nominate each indexed child and link once. Full evidence must fit the same interval."""
        from bisect import bisect_left

        code = 'ordinary_feedback_allocation'
        count = len(intervals)
        self.budget.reserve(512 * count + 256 * len(population))
        self.budget.work(3 * count)
        bounds = [item[4] for item in intervals]
        batches = [([], []) for _ in intervals]

        def locate(marker: int) -> int:
            self.budget.work(1 + count.bit_length())
            index = bisect_left(bounds, marker)
            _require(index < count and intervals[index][2] < marker < bounds[index], code)
            return index

        changes = self.rows('audit_log', "task_id=? AND id>=? AND id<? AND action IN "
                            "('chain_auto_advance','fanout_spawned','fanout_join')",
                            (key, begin, end), ('id', 'agent', 'action', 'payload'),
                            selected_index='idx_audit_log_task_id')
        self.budget.reserve(64 * len(changes))
        # The spawn is the insertion witness for every direct slot,
        # including passive carriers. Count each child exactly once.
        for change in changes:
            change['payload'] = _strict_object(change['payload'], self.budget)
            members, effects = batches[locate(change['id'])]
            effects.append(change)
            if change['action'] == 'fanout_spawned':
                ids = change['payload']['children_ids']
                _require(type(ids) is list and 1 <= len(ids) <= 8, code)
                self.budget.work(len(ids))
                for child in ids:
                    _require(type(child) is str and child in population, code)
                    population.remove(child)
                    members.append(child)
        for child in population:
            markers = self.rows('audit_log', "task_id=? AND action IN "
                                "('session_start','task_cancelled','task_native_launch_boundary')",
                                (child,), ('id',), selected_index='idx_audit_log_task_id')
            _require(markers, code)
            batches[locate(markers[0]['id'])][0].append(child)
        return batches

    def finish_history(self, current: tuple[str, ...], step: int) -> None:
        for previous, origin, n, decision, spawn, joined, members, selections, excluded in self.pending_joins:
            lower, result, session, end = origin
            ids = spawn['payload']['children_ids']
            self.budget.work(3 * len(excluded) + len(ids) + len(current) + len(self.source_events))
            self.budget.reserve(512 + 128 * len(excluded))
            batch = set(ids)
            _require(batch <= set(excluded) and batch.isdisjoint(current), 'ordinary_history')
            population = tuple(k for k in excluded if k not in batch)
            # Keep the dated descendants local to this reverse walk.
            previous.source_events = self.source_events
            intervals, limit = previous.later_allocations(origin, n, current, step, population)
            previous.outer_allocation = population
            selected = tuple(previous.join_selection(*selection, excluded) for selection in selections)
            proof = previous.past_join(decision, spawn, joined, members, selections, result, limit)
            self.retired.update(previous.retired)
            self.history.append((lower, result, session, end, proof, selected, intervals))
        self.pending_joins.clear()

    def prior_admission(self, turn: dict, post: dict, body: dict, binding: Any,
                        start: int, completed: int, code: str) -> None:
        """Verify storage evidence within the interval. This cannot establish consumption."""
        key, agent, sid = turn['id'], turn['assigned_agent'], turn['current_session_id']
        attempt_id = authority_policy_v2_attempt_id(root_task_id=key, team=turn['team'], manager_agent=agent,
                                                    manager_session_id=sid, result_id=post['id'])
        attempts = self.rows('authority_policy_v2_attempts', 'result_id=?', (post['id'],),
                             selected_index='idx_authority_policy_v2_attempts_result')
        self.absent('authority_policy_v2_attempts WHERE attempt_id=? AND result_id!=?', attempt_id, post['id'])
        self.absent('authority_policy_v2_attempts WHERE root_task_id=? AND manager_agent=? '
                    'AND manager_session_id=? AND result_id!=?', key, agent, sid, post['id'])
        if binding is None:
            _require(not attempts and OMISSION_KEY not in body, code)
        else:
            _require(type(body.get('_manager_self_evaluation')) is dict, code)
            digest = hashlib.sha256(authority_policy_v2_canonical_json_bytes(body['_manager_self_evaluation'])).hexdigest()
            expected = _marker(dict(binding.model_dump(), binding_id=binding.binding_id, assessment_digest=digest))
            if OMISSION_KEY in body:
                _require(post['status'] == 'completed' and body.get('action') in ('done', 'delegate', 'fanout', 'parallel')
                         and _marker_matches(body[OMISSION_KEY], expected), 'ordinary_marker_invalid')
                _require(not attempts, 'ordinary_competing_owner')
                _absence(self.conn, self.budget, task_id=key, agent=agent, session=sid,
                         result_id=post['id'], attempt_id=attempt_id, binding_id=binding.binding_id)
                return
            attempt = _one(attempts, code)
            self.budget.reserve(2048 + 24 * len(attempt['canonical_payload_json'].encode()))
            admitted = self.db._authority_policy_v2_attempt_from_row(attempt)
            _require(admitted.attempt_id == attempt_id and admitted.result_id == post['id']
                     and (admitted.root_task_id, admitted.manager_agent, admitted.manager_session_id) == (key, agent, sid)
                     and admitted.stage == 'admitted' and admitted.finalization_state in ('unfinalized', 'inert_closed')
                     and _marker_matches(_marker(attempt), expected), code)
            stages = self.rows('audit_log', "task_id=? AND action='authority_policy_v2_result_stage'", (key,),
                               ('id', 'action', 'agent', 'payload'), selected_index='idx_audit_log_task_id')
            matches = []
            for event in stages:
                payload = event['payload'] = _strict_object(event['payload'], self.budget)
                if (payload.get('attempt_id') == attempt_id or payload.get('result_id') == post['id']
                        or payload.get('binding_id') == binding.binding_id):
                    matches.append(event)
            _require(start < _one(matches, code)['id'] < completed
                     and self.db._authenticate_v2_result_stage_audit_uncommitted(
                         attempt, 'admitted', require_finalization=True, _history=matches), code)

    def feedback_wait(self, turn: dict, post: dict, report: Any, binding: Any, audits: list,
                      start: int, completed: int, following: int | None, known_jobs: set[str]) -> tuple:
        """A park consumes one result. Its resume belongs to the *next* claim."""
        from runtime.workflows.coding_start_history import same

        code = 'ordinary_feedback_wait'
        key, agent, sid = turn['id'], turn['assigned_agent'], turn['current_session_id']
        ids = report.waiting_on_job_ids
        _require(report.decision is None and type(ids) is list and ids, code)
        self.budget.work(len(ids) * (2 + len(ids).bit_length()))
        self.budget.reserve(2048 + 512 * len(ids))
        _require(all(type(job) is str and job for job in ids)
                 and sorted(set(ids)) == ids and json.loads(post['waiting_on_job_ids']) == ids, code)
        # The report parser also returns None for a malformed action.
        # Only the reserved assessment can accompany a decisionless wait.
        raw = post['decision_json']
        body = {}
        if raw is not None:
            body = _strict_object(raw, self.budget)
            _require(set(body) == {'_manager_self_evaluation'} and type(body['_manager_self_evaluation']) is dict, code)
        self.prior_admission(turn, post, body, binding, start, completed, code)

        _require(len(audits) == (1 if following is None else 2), code)
        park = audits[0]
        _require(completed < park['id'] and (park['action'], park['agent']) == ('task_blocked_on_jobs', agent)
                 and same(_strict_object(park['payload'], self.budget), dict(
                     agent=agent, blocking_job_ids=ids, output_summary_excerpt=report.output_summary[:200])), code)
        outcomes = {}
        for job in ids:
            record = _one(self.rows('jobs', 'id=?', (job,), ('task_id', 'agent_name', 'status')), code)
            _require(record['task_id'] == key and record['agent_name'] == agent
                     and record['status'] in ('completed', 'failed', 'rejected'), code)
            outcomes[job] = record['status']
        if following is None:
            return sid, post['id'], park['id'], None, None, None, tuple(outcomes.items())
        resume = audits[1]
        _require(park['id'] < resume['id'] < following
                 and (resume['action'], resume['agent']) == ('task_resumed_from_jobs', 'orchestrator'), code)
        payload = _strict_object(resume['payload'], self.budget)
        trigger, cause = payload['trigger'], payload['triggering_job_id']
        # A terminal notification can already be in flight when the
        # immediate post-park check wins. It never changes the claimed set.
        self.budget.work(len(ids))
        known_jobs.update(ids)
        _require(((trigger == 'job_terminal' and type(cause) is str and cause in known_jobs) or
                  (trigger in ('block_submit', 'startup_recovery', 'unknown') and cause is None))
                 and same(payload, dict(blocking_job_ids=ids, trigger=trigger, triggering_job_id=cause,
                                        job_outcomes=outcomes)), code)
        return sid, post['id'], park['id'], resume['id'], trigger, cause, tuple(outcomes.items())

    def wait_events(self, key: str) -> list[dict]:
        return self.rows('audit_log', "task_id=? AND action IN ('task_blocked_on_jobs','task_resumed_from_jobs')",
                         (key,), ('id', 'action', 'agent', 'payload'), selected_index='idx_audit_log_task_id')

    def wait_residue(self, task: dict, waits: list) -> None:
        # The atomic resume clears the list. A legacy residue can only
        # corroborate the last interval, never substitute for an earlier one.
        retained = task['blocked_on_job_ids']
        if retained is not None:
            _require(waits, 'ordinary_feedback_wait')
            self.budget.reserve(1024 + 32 * len(retained.encode()))
            last = [job for job, _ in waits[-1][-1]]
            self.budget.work(2 * len(last))
            _require(_decoded(json.loads(retained), self.budget) == last
                     and retained == json.dumps(last), 'ordinary_feedback_wait')

    def manager_actor(self, agent: str) -> bool:
        return self.db._workflow_continuation.org.orchestrator.teams.is_team_manager(agent)

    def worker_bindings(self, key: str) -> None:
        self.absent('authority_policy_v2_session_bindings WHERE root_task_id=?', key)
        self.absent("audit_log INDEXED BY idx_audit_log_task_id WHERE task_id=? AND action IN "
                    "('authority_policy_session_binding','authority_policy_selector_session_binding')", key)

    def worker_policy(self, task: dict, start: dict) -> Any:
        """Authenticate the actor's launch. The subtask still has worker purpose only."""
        from runtime.orchestrator.active_authority_policy import (
            ActivePolicySnapshot, SELECTOR_SESSION_BINDING_ACTION, SESSION_POLICY_BINDING_ACTION,
            _prepare_session_policy_binding,
        )
        from runtime.workflows.coding_start_history import same

        key, agent = task['id'], task['assigned_agent']
        launch = start['payload']
        sid = launch['session_id']
        if (key, sid) in self.worker_policies:
            return self.worker_policies[key, sid]
        self.budget.reserve(4096)
        if not self.manager_actor(agent):
            self.worker_bindings(key)
            self.worker_policies[key, sid] = None
            return None

        reader = _BindingRead(self.db, self.conn, self.budget)
        binding = reader.get_authority_policy_v2_session_binding(
            root_task_id=key, manager_agent=agent, manager_session_id=sid)
        rows = self.rows('audit_log', "task_id=? AND action IN "
            "('authority_policy_session_binding','authority_policy_selector_session_binding')", (key,),
            ('id', 'action', 'agent', 'payload'), selected_index='idx_audit_log_task_id')
        selected = []
        self.budget.work(4 * len(rows))
        self.budget.reserve(512 * len(rows))
        for row in rows:
            body = _strict_object(row['payload'], self.budget)
            if body.get('session_id') == sid:
                selected.append((row['action'], row['agent'], row['id'], body))
        provider, model = launch['executor'], launch['model'] or 'default'
        team = task['team']
        if binding is not None:
            _require(not selected, 'ordinary_mixed_binding')
            _require(binding.team == team and binding.provider_id == binding.executor_kind == provider
                     and binding.model_id == model, 'ordinary_worker_admission')
            reader._authenticate_v2_session_binding_uncommitted(binding)
        else:
            code = 'ordinary_legacy_binding'
            _require(1 <= len(selected) <= 2 and all(a == agent and i < start['id'] for _, a, i, _ in selected)
                     and selected[0][0] == SESSION_POLICY_BINDING_ACTION, code)
            legacy = selected[0][3]
            snapshot = selector = None
            if len(selected) == 2:
                _require(selected[1][0] == SELECTOR_SESSION_BINDING_ACTION, code)
                selector = reader.get_authority_policy_selector_by_id(team, selected[1][3]['selector_id'])
                _require(selector and selector.family == 'legacy_v1'
                         and selector.legacy_activation_id == legacy['activation_id'], code)
            if legacy['mode'] == 'db_release':
                activation = reader.get_authority_policy_activation(legacy['activation_id'])
                _require(activation and activation.team == team, code)
                release = reader.get_authority_policy_release(activation.release_id)
                snapshot = ActivePolicySnapshot(release, activation, selector=selector)
            _, expected, pin = _prepare_session_policy_binding(task_id=key, session_id=sid,
                agent_name=agent, snapshot=snapshot, provider_id=provider, executor_kind=provider, model_id=model)
            _require(same(legacy, expected) and same(selected[1][3] if len(selected) == 2 else None, pin), code)
        self.absent("audit_log INDEXED BY idx_audit_log_task_id WHERE task_id=? AND action='review_verdict'", key)
        self.worker_policies[key, sid] = binding
        return binding

    def park_failure(self, child: dict, row: dict, events: list, step: int) -> tuple:
        # The recovery consumed the wait, not the later ordinary
        # exhaustion. It cannot supply a live recovery exception.
        proof = self.worker_history(child, events, step, row['id'])
        return proof.receipts, proof.waits

    def worker_end(self, child: dict, events: list, step: int, row: dict | None,
                   report: Any, completion: int) -> int:
        """The last report, terminal control and last execution can have different owners."""
        key = child['id']
        parked = report and report.waiting_on_job_ids
        if parked or row is None or child['orchestration_step_count'] > 1 or self.manager_actor(child['assigned_agent']):
            proof = self.worker_turns.get(key) or self.worker_history(child, events, step, row and row['id'])
            if parked:
                _require(child['status'] == 'failed' and proof.completion > completion, 'ordinary_failed_session')
                self.exhausted[key] = child['assigned_agent'], proof.receipts
                return proof.completion
        return completion

    def worker_history(self, child: dict, events: list, step: int, result: int | None, *,
                       refused: bool = False) -> _WorkerTurns:
        """Walk launches in audit order. Only an accepted callback advances the result stream."""
        from types import SimpleNamespace
        from datetime import datetime, timedelta
        from runtime.models import BlockKind, TaskStatus
        from runtime.orchestrator.launch_refusals import _ACTION, _STARTED_FIELDS, _logical_owner

        key, agent, sid = child['id'], child['assigned_agent'], child['current_session_id']
        code = 'ordinary_feedback_allocation'
        failed = 'ordinary_failed_session'
        recovery = 'ordinary_recovery'
        turns = child['orchestration_step_count']
        posts = self.rows('task_results', 'task_id=?', (key,), selected_index='idx_cleanup_results_task_agent_id')
        audits = self.wait_events(key)
        episodes = self.rows('task_completion_recoveries', 'task_id=?', (key,),
                             selected_index='idx_task_completion_recoveries_task')
        self.budget.work(7 * len(events) + 3 * len(posts) + len(audits) + 3 * len(episodes))
        self.budget.reserve(1536 * len(events) + 1024 * (len(posts) + len(episodes)))
        stream = [e for e in events if e['action'] in (
            'session_start', 'session_end', 'completion_report', 'orchestration_step')]
        starts = tuple(e for e in stream if e['action'] == 'session_start')
        boundaries = [e for e in events if e['action'] == _ACTION]
        launched = tuple(e for e in boundaries if e['payload']['kind'] == 'started')
        by_origin = {e['origin_session_id']: e for e in episodes}
        _require(len(by_origin) == len(episodes) and len(starts) == turns + len(episodes), recovery)
        exhausted = bool(child['status'] == 'failed' and result is not None and posts
                         and posts[-1]['waiting_on_job_ids'] is not None)
        _require(turns > 0 and step < starts[0]['id'] and starts[-1]['payload']['session_id'] == sid
                 and len(posts) == turns - int(result is None)
                 and len(audits) == 2 * (turns - 1) + int(exhausted), code)
        # A result alone cannot identify a silent launch, a converted
        # recovery or the parked snapshot of a later ordinary launch.
        strict = result is None or len(starts) > 1 or exhausted or self.manager_actor(agent)
        completion = stream[-1]['id']
        debits = iter(e for e in boundaries if e['payload']['kind'] != 'started')
        debit = next(debits, None)
        # Pending losses belong to a different owner than any parked turn.
        while debit and debit['id'] < starts[0]['id']:
            debit = next(debits, None)
        if strict:
            _require(len(launched) == len(starts) and all(e['id'] > step for e in boundaries), failed)
        sessions, attempts, invocations = {}, set(), set()
        cursor = launch = 0
        previous = jobs = None
        waits, known = [], set()

        def read_launch(number: int, prior: str | None, converted: bool) -> tuple:
            nonlocal cursor, launch
            _require(cursor < len(stream) and launch < len(starts), code)
            start = stream[cursor]
            cursor += 1
            _require(start is starts[launch] and start['agent'] == agent, failed)
            end = None
            if key not in self.open_stops or launch + 1 < len(starts):
                _require(cursor < len(stream), failed)
                end = stream[cursor]
                cursor += 1
                _require(end['action'] == 'session_end' and end['agent'] == agent
                         and 'session_id' not in end['payload'], failed)
            session = start['payload']['session_id']
            purpose = 'unattributed' if converted else 'worker_execution'
            _require(session and session not in sessions and start['payload']['invocation_purpose'] == purpose,
                     'ordinary_session')
            self.worker_policy(child, start)
            sessions[session] = (start['payload']['executor'], purpose)
            if strict:
                boundary = launched[launch]
                payload = boundary['payload']
                self.budget.work(20)
                self.budget.reserve(4096 + 8 * len(child['brief']) + 16 * len(jobs or ''))
                count = number + int(converted)
                snapshot = SimpleNamespace(**dict(child, status=TaskStatus.IN_PROGRESS if count else TaskStatus.PENDING,
                    block_kind=BlockKind.BLOCKED_ON_JOB if jobs and not converted else None,
                    blocked_on_job_ids=None if converted else jobs, current_session_id=prior,
                    orchestration_step_count=count))
                logical = _logical_owner(SimpleNamespace(task=snapshot, agent=agent,
                    owner='recovery' if converted else 'ordinary', metadata={}))
                attempt, identity = payload['attempt_id'], payload['invocation_id']
                _require(start['id'] < boundary['id'] and (end is None or boundary['id'] < end['id'])
                         and boundary['agent'] == agent
                         and payload.keys() == _STARTED_FIELDS and payload['logical_owner'] == logical
                         and payload['session_id'] == session and re.fullmatch(r'sess-[0-9a-f]{32}', session)
                         and type(payload['count']) is int and payload['count'] == 0
                         and re.fullmatch(r'[0-9a-f]{32}', attempt) and re.fullmatch(r'[0-9a-f]{32}', identity)
                         and attempt != identity and attempt not in attempts and attempt not in invocations
                         and identity not in attempts and (identity not in invocations if not converted else
                             identity == launched[launch-1]['payload']['invocation_id']), failed)
                attempts.add(attempt)
                invocations.add(identity)
            launch += 1
            return start, end, session

        for number in range(turns):
            self.budget.step()
            start, end, session = read_launch(number, previous, False)
            last = number == turns - 1
            if last and result is None:
                # The new launch can be silent even when an earlier wait
                # supplied a display. No episode can claim this origin.
                _require(session == sid and session not in by_origin, failed)
                if child['status'] == 'cancelled':
                    self.absent("audit_log INDEXED BY idx_audit_log_task_id WHERE task_id=? AND action='review_verdict'",
                                key)
                    break
                _require(child['status'] == 'failed', failed)
                if refused:
                    _require(start['payload']['executor'] == 'codex', failed)
                else:
                    _require(_failure_note(child['note'], start['payload']),
                             failed)
                break
            post = posts[number]
            episode = by_origin.pop(session, None)
            if episode:
                _require(start['payload']['executor'] == 'codex', recovery)
                start, end, session = read_launch(number, session, True)
                _require(start['payload']['executor'] == 'codex' and episode['agent'] == agent
                         and episode['state'] == 'callback_consumed' and episode['provider_session_id']
                         and episode['recovery_session_id'] == episode['accepted_result_session_id'] == session
                         and episode['accepted_result_id'] == post['id'] and episode['settled_at'], recovery)
                if not last or exhausted:
                    # The park transaction overwrites the acceptance
                    # timestamp. It never stores B's completion as Q's close.
                    try:
                        claimed = datetime.fromisoformat(episode['claimed_at'])
                        settled = datetime.fromisoformat(episode['settled_at'])
                        expires = claimed + timedelta(seconds=120)
                    except (ValueError, OverflowError):
                        raise ValueError(recovery) from None
                    _require(claimed.utcoffset() == settled.utcoffset() == timedelta(0)
                             and expires.isoformat() == episode['expires_at']
                             and settled.isoformat() == episode['settled_at'], recovery)
            _require(post['session_id'] == session, 'ordinary_start')
            _require(post['agent'] == agent and (post['decision_json'] is None or self.manager_actor(agent))
                     and cursor < len(stream)
                     and stream[cursor]['action'] == 'completion_report', code)
            completed = stream[cursor]
            cursor += 1
            if last and not exhausted:
                # The terminal reader has already matched the report body
                # and, for a completed recovery, both settlement reports.
                _require(post['id'] == result and session == sid and post['waiting_on_job_ids'] is None
                         and post['status'] == ('completed' if child['status'] == 'completed' else 'blocked'), code)
                if episode:
                    _require(episode == self.recoveries.get(key) and cursor < len(stream)
                             and stream[cursor]['action'] == 'completion_report'
                             and child['note'] == post['output_summary']
                             and child['final_output_dir'] == post['output_dir'], recovery)
                    cursor += 1
                break
            _require(post['status'] == 'blocked' and (launch < len(starts) if not last else
                     post['id'] == result and session == sid and child['blocked_on_job_ids']), code)
            turn = dict(child, current_session_id=session, status='in_progress', orchestration_step_count=number + 1)
            report, done, begin = self.report(turn, post, [start, end, completed], manager=False,
                                              settled=True, recovered=bool(episode))
            following = None if last else starts[launch]['id']
            wait = self.feedback_wait(turn, post, report, self.worker_policies[key, session],
                                      audits[2*number:2*number+2], begin, done, following, known)
            waits.append(wait)
            previous = session
            self.budget.reserve(512 + 12 * len(post['waiting_on_job_ids'].encode()))
            jobs = json.dumps(report.waiting_on_job_ids)
            # A refusal debits the still-blocked snapshot. A successful
            # resume spends that park, but a winning failure leaves it intact.
            losses = []
            while debit and (last or debit['id'] < following):
                _require(wait[2] < debit['id'] and (last or debit['id'] < wait[3]), failed)
                losses.append(debit)
                debit = next(debits, None)
            if losses or last:
                blocked = SimpleNamespace(**dict(turn, status=TaskStatus.IN_PROGRESS,
                    block_kind=BlockKind.BLOCKED_ON_JOB, blocked_on_job_ids=jobs))
                self.refusals(child, blocked, losses, failed, exhausted=last)
                if last:
                    if episode:
                        from runtime.orchestrator.launch_refusals import _LIMIT
                        _require(len(losses) == _LIMIT and child['completed_at'], failed)
                    completion = self.delegated_review(child, losses[-1]['id'], report.verdict, failed)
        _require(not by_origin and launch == len(starts) and cursor == len(stream), recovery)
        _require(debit is None, failed)
        self.wait_residue(child, waits)
        if strict:
            refused_sessions = set()
            for event in boundaries:
                if event['payload']['kind'] == 'started':
                    continue
                payload = event['payload']
                _require(payload['kind'] == 'refused' and payload['session_id'] not in sessions
                         and payload['attempt_id'] not in attempts and payload['attempt_id'] not in invocations
                         and payload['invocation_id'] not in invocations and payload['invocation_id'] not in attempts
                         and (not refused or event['id'] < starts[-1]['id']), failed)
                refused_sid = payload['session_id']
                _require(refused_sid not in refused_sessions, failed)
                refused_sessions.add(refused_sid)
                attempts.add(payload['attempt_id'])
                invocations.add(payload['invocation_id'])
            usage = self.rows('session_token_usage', 'task_id=?', (key,),
                ('agent', 'session_id', 'executor', 'scope_type', 'scope_id', 'thread_id', 'invocation_purpose'),
                selected_index='idx_session_token_usage_task')
            self.budget.work(2 * len(usage))
            # Usage is optional per launch. A later charge cannot satisfy
            # an earlier missing result or belong to a different worker.
            ordered = iter(sessions)
            for row in usage:
                session = row['session_id']
                _require(session in ordered and (row['agent'], row['scope_type'], row['scope_id'], row['thread_id'])
                         == (agent, 'task', key, None) and row['executor'] == sessions[session][0]
                         and row['invocation_purpose'] in (None, sessions[session][1]), failed)
        receipts = tuple((e['id'], e['payload']['attempt_id'], e['payload']['invocation_id'],
                          e['payload']['session_id']) for e in boundaries)
        proof = _WorkerTurns(starts, launched, completion, posts, tuple(waits), receipts)
        self.worker_turns[key] = proof
        return proof

    def worker_intervals(self, child: dict, events: list, member: tuple, step: int, end: int,
                         accepted: int, limit: int) -> tuple:
        """Use this view's proof for the historical interval and its task-wide display."""
        code = 'ordinary_feedback_allocation'
        key, sid, result, completion, agent = member[:5]
        _require(step < completion < end, code)
        if sid is None:
            self.worker_bindings(key)
            self.absent("audit_log INDEXED BY idx_audit_log_task_id WHERE task_id=? "
                        "AND action IN ('task_blocked_on_jobs','task_resumed_from_jobs')", key)
            special = member[6]
            _require(not child['orchestration_step_count'] and result is None and special
                     and special[-1][0] == completion and self.retired[key] == (agent, special), code)
            return ()
        proof = self.worker_turns.get(key) or self.worker_history(child, events, step, result)
        self.worker_bounds(proof, member, step, end, accepted, limit)
        return proof.waits

    def worker_bounds(self, proof: _WorkerTurns, member: tuple, step: int, end: int,
                      accepted: int, limit: int) -> None:
        key, _, _, completion, agent = member[:5]
        code = 'ordinary_feedback_allocation'
        self.budget.work(len(proof.receipts) + len(proof.posts) + 1)
        _require((proof.completion == completion or member[11] == 'cancelled'
                  and proof.starts[-1]['id'] < completion and proof.completion < end)
                 and proof.starts[0]['id'] > step
                 and all(step < row[0] < end for row in proof.receipts)
                 and all(accepted < row['id'] < limit for row in proof.posts), code)
        self.retired[key] = agent, proof.receipts

    def feedback_result(self, row: dict, post: dict, agent: str) -> str:
        from runtime.infrastructure.db.tasks import _attachment_emitted_timestamp

        code = 'ordinary_feedback_pair'
        reason = row['output_summary']
        _require(post['id'] < row['id'] and row['task_id'] == post['task_id']
                 and row['agent'] == agent and row['session_id'] == ''
                 and row['status'] == 'completed' and type(row['confidence_score']) is int and row['confidence_score'] == 0
                 and type(reason) is str and reason and row['risks_flagged'] == '[]'
                 and all(row[k] is None for k in ('decision_json', 'verdict', 'waiting_on_job_ids',
                     'local_ci', 'learnings', 'duration_seconds', 'token_count', 'output_dir')), code)
        # REAL costs are outside the ordinary row projection. A PK
        # null check suffices here, without fetching an untrusted cost.
        self.absent('task_results WHERE id=? AND estimated_cost IS NOT NULL', row['id'])
        try:
            _attachment_emitted_timestamp(row['created_at'])
        except ValueError as exc:
            raise ValueError('ordinary_feedback_timestamp') from exc
        return reason

    def attachment_marker(self, feedback: dict, post: dict, row: dict, decision: Any,
                          number: int, opportunity: int, reason: str) -> tuple:
        """A correction links a structured proposal to its immediate system result."""
        from runtime.infrastructure.db.tasks import _attachment_emitted_timestamp
        from runtime.workflows.coding_start_history import same

        code = 'ordinary_feedback_pair'
        marker = feedback['payload']['attachment_correction']
        _require(type(marker) is dict and post['decision_json'] is not None and 0 < post['id'] < row['id']
                 and 1 <= opportunity <= 2 and decision.action in ('delegate', 'fanout'), code)
        _require(marker.get('accepted_session_id') == post['session_id'], 'ordinary_feedback_session')
        error = marker.get('error_code')
        _require(type(error) is str, code)
        expected = dict(version=1, opportunity=opportunity, accepted_result_id=post['id'],
                        accepted_session_id=post['session_id'], feedback_result_id=row['id'], error_code=error)
        _require(feedback['agent'] == 'orchestrator' and same(feedback['payload'], dict(step_number=number,
                 decision=dict(action='feedback', reason=reason), attachment_correction=expected)), code)
        stamp = _one(self.rows('audit_log', 'id=?', (feedback['id'],), ('timestamp',)), code)
        try:
            _attachment_emitted_timestamp(stamp['timestamp'])
            _attachment_emitted_timestamp(post['created_at'])
        except ValueError as exc:
            raise ValueError('ordinary_feedback_timestamp') from exc
        self.attachment_reason(decision, error, reason)
        return feedback['id'], tuple(expected.values())

    def feedback_display(self, task: dict, events: list, member: tuple, latest: int) -> tuple:
        """Pair the two ordered streams on this task. Plain feedback has no result pointer."""
        from runtime.models import NextStep
        from runtime.workflows.coding_start_history import same

        code = 'ordinary_feedback_pair'
        key, sid, current, terminal, agent = member[:5]

        self.budget.work(4 * len(events))
        self.budget.reserve(512 * len(events))
        intervals = []
        for event in events:
            if event['action'] == 'session_start':
                intervals.append([])
            if event['action'] in ('session_start', 'session_end', 'completion_report', 'orchestration_step'):
                _require(intervals, code)
                intervals[-1].append(event)
        _require(task['task_type'] == 'task' and sid and intervals
                 and len(intervals) == task['orchestration_step_count']
                 and intervals[-1][0]['payload']['session_id'] == sid, code)
        # The last no-POST interval was independently settled by join_member.
        # A pending cancellation instead retains the preceding report's SID.
        if current is None:
            _require(len(intervals[-1]) == 2, code)
            terminal = intervals.pop()[0]['id']
        else:
            _require(task['status'] == 'cancelled', code)
        _require(intervals and intervals[-1][-1]['id'] < terminal, code)
        results = self.rows('task_results', 'task_id=?', (key,), selected_index='idx_cleanup_results_task_agent_id')
        self.budget.work(len(results))
        self.budget.reserve(512 * len(results))
        wait_events = self.wait_events(key)
        seen, pairs, waits, checks = set(), [], [], []
        known_jobs: set[str] = set()
        pos = marked = 0
        reader = _BindingRead(self.db, self.conn, self.budget)
        for number, interval in enumerate(intervals, 1):
            self.budget.step()
            _require(pos < len(results), code)
            post = results[pos]
            pos += 1
            session = interval[0]['payload']['session_id']
            _require(session and session not in seen and post['id'] > 0
                     and len(interval) >= 3 and interval[1]['action'] == 'session_end'
                     and 'session_id' not in interval[1]['payload'] and interval[2]['action'] == 'completion_report', code)
            seen.add(session)
            steps = interval[3:]
            _require(all(e['action'] == 'orchestration_step' and e['agent'] == 'orchestrator'
                         and type(e['payload']['decision']) is dict for e in steps), code)
            waiting = post['status'] == 'blocked'
            _require(waiting or post['status'] == 'completed' and post['waiting_on_job_ids'] is None, code)
            if waiting:
                _require(not steps and number < len(intervals), code)
            binding = reader.get_authority_policy_v2_session_binding(
                root_task_id=key, manager_agent=agent, manager_session_id=session)
            self.legacy_binding(key, agent, session, binding is not None)
            if binding is not None:
                _require(binding.team == task['team'], code)
                reader._authenticate_v2_session_binding_uncommitted(binding)
            turn = dict(task, current_session_id=session, status='in_progress', orchestration_step_count=number)
            report, completed, start = self.report(turn, post, interval, manager=True, settled=True)
            if waiting:
                index = 2 * len(waits)
                waits.append(self.feedback_wait(turn, post, report, binding, wait_events[index:index + 2],
                                                start, completed, intervals[number][0]['id'], known_jobs))
                continue
            _require(pos < len(results), code)
            if post['decision_json'] is None:
                body = {}
                _require(binding is None and report.decision is None, code)
                decision = NextStep(**_strict_object(report.output_summary.strip(), self.budget))
            else:
                body = _strict_object(post['decision_json'], self.budget)
                decision = report.decision
                _require(decision is not None, code)
            _require(steps, code)
            self.prior_admission(turn, post, body, binding, start, completed, code)
            if steps[-1]['payload']['decision']['action'] != 'feedback':
                # A successful dispatch has one POST and one step. Its
                # upper bounds are the next start and the next manager POST.
                applied = _one(steps, code)
                _require(number < len(intervals) and completed < applied['id']
                         and decision.action in ('delegate', 'fanout')
                         and same(applied['payload'], dict(step_number=number,
                                  decision=decision.model_dump(exclude_none=True))), code)
                checks.append((None, turn, decision, applied['id'], post['id'], intervals[number][0]['id'],
                               results[pos]['id'], None))
                continue
            row, feedback = results[pos], steps[-1]
            pos += 1
            reason = self.feedback_result(row, post, agent)
            expected = dict(step_number=number, decision=dict(action='feedback', reason=reason))
            if decision.action in ('workflow_control', 'workflow_wait'):
                _require(len(steps) == 1 and completed < feedback['id'] and reason ==
                         'workflow_run_not_owned: control/wait requires an admitted owned @2 run; no workflow effect applied', code)
            else:
                _require(decision.action in ('delegate', 'fanout') and len(steps) == 2
                         and completed < steps[0]['id'] < feedback['id']
                         and same(steps[0]['payload'], dict(step_number=number,
                             decision=decision.model_dump(exclude_none=True))), code)
                if 'attachment_correction' in feedback['payload']:
                    marked += 1
                    _require(report.decision is not None, code)
                    self.attachment_marker(feedback, post, row, decision, number, marked, reason)
                else:
                    if reason.startswith('Invalid task attributes: '):
                        # Object equality does not compare field order.
                        # The writer formats errors in submitted order.
                        for logged in (interval[2]['payload']['decision'], steps[0]['payload']['decision']):
                            if logged is not None:
                                self.attribute_order(decision, logged)
                checks.append((len(pairs), turn, decision, steps[0]['id'], post['id'], feedback['id'],
                               row['id'], feedback))
            if decision.action in ('workflow_control', 'workflow_wait') or 'attachment_correction' not in feedback['payload']:
                _require(same(feedback['payload'], expected), code)
            pairs.append((session, post['id'], completed, steps[0]['id'], feedback['id'], row['id'], reason, ()))
        _require(pos == len(results) and pairs and results[-1]['id'] == latest
                 and (current is None and sid not in seen or current == results[-2]['id']), code)
        _require(len(wait_events) == 2 * len(waits), 'ordinary_feedback_wait')
        self.wait_residue(task, waits)
        # The index includes earlier, intervening and later siblings. Assign
        # all of them before dating any retry, including a zero-child rejection.
        children = self.rows('tasks', 'parent_task_id=?', (key,), ('id',), selected_index='idx_tasks_parent')
        self.budget.work(len(children) + 2 * len(checks))
        self.budget.reserve(128 * len(children) + 256 * len(checks))
        turns = [check[1:] for check in checks]
        batches = self.allocation_batches(key, {child['id'] for child in children}, turns,
                                          intervals[0][0]['id'], terminal)
        # Each feedback owner has its own direct population. Even a
        # second manager in this fanout must not inherit this one's walk.
        walk = _Dispatch(self.db, self.conn, task, self.budget)
        walk.outer_allocation = self.outer_allocation
        self.budget.work(len(self.nested_insertions))
        self.budget.reserve(256 * len(self.nested_insertions))
        walk.nested_insertions.update(self.nested_insertions)
        later = ()
        delegates = []
        rejections = []
        for (index, *interval), batch in reversed(list(zip(checks, batches, strict=True))):
            turn, _, step, accepted, *_ = interval
            self.budget.work(1 + len(later))
            self.budget.reserve(512 + 32 * len(later))
            allocation = walk.allocation_outcome(*interval, batch, later, rejections)
            if index is None:
                delegates.append((turn['current_session_id'], accepted, step, allocation))
            else:
                pairs[index] = (*pairs[index][:-1], allocation)
            self.inner_members.extend(allocation[0])
            later = tuple(m[0] for m in allocation[0]) + later
        walk.check_rejections(rejections)
        self.budget.work(len(walk.retired))
        self.budget.reserve(256 * len(walk.retired))
        self.retired.update(walk.retired)
        return (latest, tuple(pairs), tuple(waits), tuple(delegates)), dict(verdict=None, confidence_score=0)

    def check_rejections(self, rejections: list) -> None:
        # The reverse walk now has failure bounds from *each* joined
        # batch. Date absence only with the suffix at the actual lookup.
        for args in rejections:
            self.initial_reason(*args)

    def allocation_outcome(self, turn: dict, decision: Any, step: int, accepted: int, end: int, limit: int,
                           feedback: dict | None, batch: tuple, later: tuple[str, ...], rejections: list) -> tuple:
        """Both retained readers use actual insertions to distinguish rejection from rollback."""
        code = 'ordinary_feedback_allocation'
        direct, effects = batch
        if feedback and 'attachment_correction' in feedback['payload']:
            _require(not direct and not effects, code)
            marker = feedback['payload']['attachment_correction']
            return (), (end, limit, feedback['payload']['decision']['reason'], marker['opportunity'], marker['error_code']), ()
        if not direct:
            _require(feedback and not effects, code)
            reason = feedback['payload']['decision']['reason']
            self.budget.reserve(512)
            rejections.append((turn, decision, step, end, reason, later))
            return (), (end, limit, reason), ()
        if decision.action == 'delegate':
            _require(all(e['action'] == 'chain_auto_advance' for e in effects), code)
            return self.feedback_chain(turn, decision, step, accepted, end, limit, feedback, batch, later)

        _require(decision.action == 'fanout' and feedback is None and len(effects) == 2
                 and effects[0]['action'] == 'fanout_spawned' and effects[1]['action'] == 'fanout_join'
                 and effects[0]['payload']['children_ids'] == direct, code)
        prior = _Dispatch(self.db, self.conn, turn, self.budget)
        prior.prior_allocation = True
        self.budget.work(len(self.outer_allocation) + len(later) + len(direct))
        self.budget.reserve(512 + 32 * (len(self.outer_allocation) + len(later) + len(direct)))
        self.budget.work(len(self.nested_insertions))
        self.budget.reserve(256 * len(self.nested_insertions))
        prior.outer_allocation = later + self.outer_allocation + tuple(self.nested_insertions)
        spawn = effects[0]
        joined, evidence, selections = prior.past_members(decision, step, spawn, end, direct[0], effects=effects)
        excluded = tuple(direct) + later
        selected = tuple(prior.join_selection(*selection, excluded) for selection in selections)
        receipt = prior.past_join(decision, spawn, joined, evidence, selections, accepted, limit)
        # Only after authenticating every carrier, actual link, and join
        # may earlier lookups treat those allocations as still absent.
        self.budget.work(len(prior.inner_members))
        self.budget.reserve(256 * len(prior.inner_members))
        self.nested_insertions.update((m[0], step) for m in prior.inner_members)
        self.budget.work(len(prior.joined_failures))
        self.budget.reserve(256 * len(prior.joined_failures))
        self.joined_failures.update(prior.joined_failures)
        self.retired.update(prior.retired)
        return receipt[2], receipt[:2], selected

    def feedback_chain(self, turn: dict, decision: Any, step: int, accepted: int, end: int, limit: int,
                       feedback: dict | None, batch: tuple, later: tuple[str, ...]) -> tuple:
        """Verify the actual linked prefix, including the outcome of its last member."""
        allocation = 'ordinary_feedback_allocation'
        code = 'ordinary_chain_feedback' if feedback else allocation
        current, changes = batch
        self.budget.work(4 * len(current) + len(later))
        self.budget.reserve(512 + 256 * len(current) + 16 * len(later))
        _require(decision.action == 'delegate' and len(current) == len(changes) + 1
                 and len(changes) <= len(decision.then), allocation)
        if feedback:
            turn = dict(turn, note=feedback['payload']['decision']['reason'])
        prior = _Dispatch(self.db, self.conn, turn, self.budget)
        prior.prior_allocation = True
        first = changes[0]['payload']['triggering_child_id'] if changes else current[0]
        _require(first in current, allocation)
        if not feedback:
            child = _one(prior.rows('tasks', 'id=?', (first,), ('brief',)), allocation)
            _require(child['brief'] == (decision.prompt or ''), allocation)
        members, selections, policy, action = prior.chain_members(decision, step, changes, first)
        ids = tuple(m[0] for m in members)
        _require(set(current) == set(ids), allocation)
        waits = []
        for i, (member, (child, _, events)) in enumerate(zip(members, selections, strict=True)):
            self.budget.step()
            lower = changes[i - 1]['id'] if i else step
            _require(lower < member[3] < end, code)
            if child['status'] == 'cancelled':
                # The stop has no current result. Earlier waits still
                # belong to this allocation and both of its clocks.
                _require(i == len(changes) and member[2] is None and not feedback, code)
                if member[1]:
                    waits.append(prior.worker_intervals(child, events, member, lower, end, accepted, limit))
            else:
                _require(child['status'] == 'completed' or child['status'] == 'failed'
                         and i == len(changes) and not feedback, code)
                waits.append(prior.worker_intervals(child, events, member, lower, end, accepted, limit))
                if member[2] is not None:
                    accepted = member[2]
            self.retired.setdefault(member[0], (member[4], ()))
        if feedback:
            prior.archived_feedback(prior.task, action, members, feedback, '', step, selections)
        elif action is not None and action.kind == 'advance':
            # No further link or child in this *closed* interval. A
            # failed insert and lost attachment leave the same prefix.
            # The delegated outcome independently corroborates the trigger
            # even if both the result and report have been displaced.
            self.delegated_review(selections[-1][0], members[-1][3], members[-1][-1], code, end)
        else:
            _require(action is None or action.kind == 'wake' and action.reason in
                     ('chain_complete', 'verdict_mismatch', 'reviewer_non_approve'), code)
        self.retired.update(prior.retired)
        # Only the first insertion ran the retry check. An advance still
        # authenticates selection but cannot introduce a retry edge.
        return tuple(members), (policy, action and action.reason, tuple(waits)), tuple(
            prior.join_selection(*selection, () if i else ids + later) for i, selection in enumerate(selections))

    def attachment_reason(self, decision: Any, error: str, reason: str) -> None:
        """Match only native emissions at a declared reference, without reopening uploaded files."""
        from runtime.infrastructure.task_attachment_store import (
            TaskAttachmentInvalidName, TaskAttachmentUnsupportedType, resolve_content_type,
            sanitize_display_name, validate_storage_key,
        )
        from runtime.orchestrator.run_step import _attachment_feedback_text

        code = 'ordinary_feedback_attachment'
        fanout = decision.action == 'fanout'
        seen = set()
        for i, child in enumerate(decision.children if fanout else [decision]):
            self.budget.work(1 + len(child.then))
            for j, leg in enumerate((child, *child.then)):
                refs = leg.attachments or []
                if not refs:
                    continue
                path = f'children[{i}].' + (f'then[{j-1}].' if j else '') + 'attachments' if fanout else None
                self.budget.reserve(8192 + 256 * len(refs))
                if len(refs) > 5:
                    _require(error == 'too_many_attachments'
                             and reason == _attachment_feedback_text(dict(code=error, max=5), path), code)
                    return
                for ref in refs:
                    self.budget.step()
                    key = validate_storage_key(ref.storage_key)
                    detail = dict(code=error, storage_key=key)
                    if key in seen:
                        _require(error == 'duplicate_attachment' and reason == _attachment_feedback_text(detail, path), code)
                        return
                    seen.add(key)
                    if error == 'attachment_already_claimed':
                        links = self.rows('task_attachments', 'storage_key=?', (key,), ('task_id',))
                        if links:
                            detail['task_id'] = _one(links, code)['task_id']
                            if reason == _attachment_feedback_text(detail, path):
                                return
                    if error == 'task_attachment_not_found' and reason == _attachment_feedback_text(detail, path):
                        return
                    try:
                        resolve_content_type(sanitize_display_name(ref.display_name or 'attachment'), None)
                    except (TaskAttachmentInvalidName, TaskAttachmentUnsupportedType) as exc:
                        actual = ('invalid_attachment_display_name' if isinstance(exc, TaskAttachmentInvalidName)
                                  else 'unsupported_attachment_type')
                        _require(error == actual and reason == _attachment_feedback_text(dict(code=actual), path), code)
                        return
        _require(False, code)

    def saved_failure(self, task: dict, post: dict, start: int, end: int, launch: dict) -> None:
        """A failed provider can leave one unconsumed, bound ordinary result."""
        from runtime.infrastructure.workflow_task_ownership import selected_owner
        from runtime.models import NextStep
        from runtime.workflows._read_exhaustion import ReadExhaustion
        from runtime.workflows.sequential_refusals import HistoryRefusal
        from runtime.orchestrator.orchestrator import completion_report_from_result_row

        code = 'ordinary_competing_owner'
        key, agent, sid = task['id'], task['assigned_agent'], task['current_session_id']
        _require((post['task_id'], post['agent'], post['session_id']) == (key, agent, sid)
                 and task['task_type'] == 'task' and task['parent_task_id'] is None
                 and selected_owner(self.conn, key, self.org, targeted=True) == ('legacy', None, None)
                 and post['status'] == 'completed' and post['waiting_on_job_ids'] is None
                 and post['id'] > 0 and type(post['confidence_score']) is int
                 and type(post['output_summary']) is str and type(post['decision_json']) in (str, type(None))
                 and _failure_note(task['note'], launch), code)
        self.absent('manager_supersessions WHERE predecessor_task_id=?', key)
        self.absent('tasks WHERE id=? AND (cancelled_at IS NOT NULL OR active_chain IS NOT NULL '
                    'OR active_fanout IS NOT NULL OR block_kind IS NOT NULL OR blocked_on_job_ids IS NOT NULL)', key)
        self.absent('tasks INDEXED BY idx_tasks_parent WHERE parent_task_id=?', key)
        self.absent('authority_policy_v2_root_dispatch WHERE root_task_id=?', key)
        self.absent('task_results WHERE id=? AND estimated_cost IS NOT NULL', post['id'])
        self.absent('workflow_seq_consumption_receipts WHERE result_id=?', post['id'])
        self.absent("audit_log INDEXED BY idx_audit_log_task_id WHERE task_id=? AND action IN "
                    "('orchestration_step','task_cancelled','task_blocked_on_jobs','task_resumed_from_jobs',"
                    "'fanout_spawned','chain_auto_advance','escalation_refused')", key)
        self.budget.reserve(32768 + 80 * sum(len(v.encode()) for v in post.values() if type(v) is str))
        structured = post['decision_json'] is not None
        try:
            body = _strict_object(post['decision_json'], self.budget) if structured else {}
        except ReadExhaustion:
            raise
        except ValueError as exc:
            raise HistoryRefusal(code) from exc
        report = completion_report_from_result_row(key, post)
        proposal = report.decision
        if not structured:
            # Native fallback accepts only a JSON object. Parse it strictly
            # before NextStep so neither duplicate keys nor a generated
            # escalation can stand in for a proposal. It carries no binding.
            try:
                legacy = _strict_object(report.output_summary.strip(), self.budget)
                _require(OMISSION_KEY not in legacy and '_manager_self_evaluation' not in legacy, code)
                proposal = NextStep(**legacy)
            except ReadExhaustion:
                raise
            except ValueError as exc:
                raise HistoryRefusal('ordinary_legacy_proposal') from exc
        # A root's accepted escalation survives provider failure. All
        # other ordinary proposals here stopped before decision application.
        # Scope and retry checks at consumption cannot date their storage.
        from runtime.infrastructure.db.tasks import _attachment_emitted_timestamp
        _attachment_emitted_timestamp(post['created_at'])
        # The optional verdict survives only in the saved callback.
        # It supplies no evidence of consumption or additional authority.
        _require(proposal is not None and proposal.escalation is None
                 and report.verdict == post['verdict']
                 and all(post[k] is None for k in ('learnings', 'duration_seconds', 'token_count'))
                 and (post['risks_flagged'] is None or json.loads(post['risks_flagged']) == report.risks_flagged)
                 and (post['local_ci'] is None or report.local_ci is not None
                      and _strict_object(post['local_ci'], self.budget) == report.local_ci.model_dump()), code)
        # A worker-owned root has a manager_decision start but normally no
        # authority policy. Check any actual binding, including mixed rows.
        reader = _BindingRead(self.db, self.conn, self.budget)
        binding = reader.get_authority_policy_v2_session_binding(
            root_task_id=key, manager_agent=agent, manager_session_id=sid)
        self.absent('authority_policy_v2_session_bindings WHERE root_task_id=? '
                    'AND (manager_agent!=? OR manager_session_id!=?)', key, agent, sid)
        legacy = self.rows('audit_log', "task_id=? AND action='authority_policy_session_binding'", (key,),
                           ('agent', 'payload'), selected_index='idx_audit_log_task_id')
        if binding is not None:
            _require(not legacy and binding.team == task['team'], code)
            reader._authenticate_v2_session_binding_uncommitted(binding)
        elif legacy:
            record = _one(legacy, code)
            payload = _strict_object(record['payload'], self.budget)
            _require(record['agent'] == agent and payload['session_id'] == sid
                     and payload['mode'] in ('legacy_static', 'db_release')
                     and (payload['mode'] == 'db_release' or '_manager_self_evaluation' not in body), code)
        else:
            _require('_manager_self_evaluation' not in body, code)
        self.prior_admission(task, post, body, binding, start, end, code)

    def retry_status(self, target: str, step: int, feedback: int) -> str:
        """Bound a failure relative to the original lookup, never a new retry right.

        A matching end precedes the failure write. Only a later witness
        can put that write before the decision. Without either bound the
        two orders can be indistinguishable, even with intact histories.
        """
        from runtime.workflows.coding_start_history import same

        code = 'ordinary_feedback_reason'
        rows = self.rows('tasks', 'id=?', (target,), (
            'id', 'team', 'status', 'assigned_agent', 'parent_task_id', 'task_type', 'current_session_id',
            'orchestration_step_count', 'note', 'completed_at'))
        if not rows:
            return 'missing'
        task = _one(rows, code)
        if task['status'] != 'failed':
            return 'not_failed'
        # A passive chain or a pending loss has no worker launch here.
        # Require its own terminal evidence and an earlier join in this
        # snapshot. The full rendered join must also match before use.
        if target in self.joined_failures:
            _require(task['parent_task_id'] == self.source and task['current_session_id'] is None
                     and self.joined_failures[target] < step, code)
            return 'failed'
        events = self.rows('audit_log', "task_id=? AND action IN ('session_start','session_end',"
                           "'completion_report','review_verdict')", (target,), ('id', 'agent', 'action', 'payload'),
                           selected_index='idx_audit_log_task_id')
        if not events:
            _require(not task['current_session_id'], code)
            return 'undated'
        self.budget.work(5 * len(events))
        starts = [e for e in events if e['action'] == 'session_start']
        ends = [e for e in events if e['action'] == 'session_end']
        sid, agent = task['current_session_id'], task['assigned_agent']
        _require(starts and len(starts) == len(ends) and sid and task['completed_at'], code)
        start, end = starts[-1], ends[-1]
        body = _strict_object(start['payload'], self.budget)
        _require(start['agent'] == end['agent'] == agent and start['id'] < end['id']
                 and body['session_id'] == sid and 'session_id' not in _strict_object(end['payload'], self.budget), code)
        reports = [e for e in events if e['action'] == 'completion_report']
        reviews = [e for e in events if e['action'] == 'review_verdict']
        if not reports and len(starts) == 1:
            _require(task['orchestration_step_count'] == 1 and body['invocation_purpose'] ==
                     ('worker_execution' if task['task_type'] == 'subtask' else 'manager_decision'), code)
            self.absent('task_completion_recoveries INDEXED BY idx_task_completion_recoveries_task WHERE task_id=?',
                        target)
            # Never filter by SID first. A foreign or duplicate row is a
            # contradiction, not the zero-POST witness for an earlier failure.
            stored = self.rows('task_results', 'task_id=?', (target,),
                               selected_index='idx_cleanup_results_task_agent_id')
            if stored:
                _require(not reviews and start['id'] < step < feedback < end['id'], 'ordinary_competing_owner')
                self.saved_failure(task, _one(stored, 'ordinary_competing_owner'), start['id'], end['id'], body)
        # A provider spanning the decision through feedback cannot have
        # failed at the lookup. A start inside the interval alone tells
        # us nothing about the ordering of the lookup and the failure.
        if feedback < end['id']:
            _require(not any(review['id'] <= end['id'] for review in reviews), code)
            return 'not_failed'
        if not reviews or reports:
            return 'undated'
        # An explicit POST can also say "rejected". Only use the unique
        # no-POST delegated failure tail as a post-write witness here.
        review = _one(reviews, code)
        parent = _one(self.rows('tasks', 'id=?', (task['parent_task_id'],), ('team', 'assigned_agent')), code)
        teams = self.db._workflow_continuation.org.orchestrator.teams
        manager = teams.manager_for_team(parent['team'])
        reviewer = parent['assigned_agent'] if manager.kind == 'human' else manager.name
        _require(len(starts) == len(ends) == task['orchestration_step_count'] == 1
                 and task['task_type'] == 'subtask' and body['invocation_purpose'] == 'worker_execution'
                 and end['id'] < review['id'] and review['agent'] == reviewer and not teams.is_team_manager(agent)
                 and _failure_note(task['note'], body)
                 and same(_strict_object(review['payload'], self.budget),
                          dict(verdict='rejected', feedback=task['note'], reviewed_agent=agent)), code)
        return 'failed' if review['id'] < step else 'undated'

    def retry_reason(self, turn: dict, children: list, fanout: bool, step: int, feedback: int,
                     reason: str, later: tuple[str, ...]) -> None:
        from runtime.infrastructure.db.tasks import InvalidLineage

        code = 'ordinary_feedback_reason'
        reader = _RetryRead(self.db, self.conn, self.budget, later)
        for i, child in enumerate(children):
            self.budget.work(1 + len(later) + len(self.outer_allocation))
            target = child.revisit_of_task_id
            # The same claim wrote the rejection. It cannot have observed
            # itself failed. Neither can a still-live independent producer.
            if target is None:
                status = 'omitted'
            elif target in later or target in self.outer_allocation or self.nested_insertions.get(target, 0) > step:
                status = 'missing'
            elif target == turn['id']:
                status = 'not_failed'
            else:
                status = self.retry_status(target, step, feedback)
            if status == 'not_failed':
                retry = InvalidLineage('retry_not_failed')
            elif status == 'missing':
                retry = InvalidLineage('retry_not_found')
            else:
                retry = reader.verify_retry_link(turn['id'], child.agent, target)
            prefix = f'fanout child {i + 1}: ' if fanout else ''
            errors = ['retry_not_failed'] if status == 'undated' else []
            if isinstance(retry, InvalidLineage):
                errors.append(retry.reason)
            for error in errors:
                detail = (f'{prefix}FAILED child retry for {child.agent!r}: {error} '
                          '(revisit_of_task_id required and must identify a valid failed predecessor)')
                # The transactional recheck emits just the code. A target
                # known live throughout already lost at the detailed check.
                forms = (detail,) if error in ('retry_not_failed', 'retry_not_found') else (detail, error)
                if any(reason == (f'Invalid revisit_of_task_id: {text}. When re-delegating to an agent '
                        'with a FAILED child under this parent, you MUST set revisit_of_task_id to that failed '
                        "predecessor's task id.") for text in forms):
                    return
            _require(isinstance(retry, VerifiedRetry), code)
        _require(False, code)

    def initial_reason(self, turn: dict, decision: Any, step: int, feedback: int, reason: str,
                       later: tuple[str, ...]) -> None:
        """Match the rejection to the submitted legs. Historical configuration is not today's roster."""
        from runtime.orchestrator.run_step import _reviewer_omitted_expectation_error

        code = 'ordinary_feedback_reason'
        fanout = decision.action == 'fanout'
        label = 'fan-out' if fanout else 'delegation'
        children = decision.children if fanout else [decision]
        self.budget.reserve(4096 + 16 * len(reason))
        if reason.startswith('Invalid revisit_of_task_id: '):
            self.retry_reason(turn, children, fanout, step, feedback, reason, later)
            return
        targets, attributes = [], {}
        for i, child in enumerate(children):
            self.budget.work(1 + len(child.then))
            for j, leg in enumerate((child, *child.then)):
                if (j or child.then) and leg.expect_verdict is None and reason == (
                        f'Invalid {label}: {_reviewer_omitted_expectation_error(leg.agent)} '
                        'Correct the decision and re-submit with expect_verdict: "APPROVE" on the reviewer leg.'):
                    return
                if (not fanout or not j) and leg.agent and leg.agent != turn['assigned_agent']:
                    targets.append(leg.agent)
                if 'attributes' in leg.model_fields_set:
                    path = (f'children[{i}].' if fanout else '') + (f'then[{j-1}].' if j else '')
                    attributes[path + 'attributes'] = leg.attributes
                if leg.model_fields_set & {'model', 'reasoning_effort'} or not j and child.revisit_of_task_id:
                    where = f'fanout child {i + 1}' if fanout else 'delegate first leg'
                    if j:
                        where += f' then leg {j}'
                    if (reason.startswith(f'Invalid model/effort on {where} ({leg.agent}): ')
                            and '. Valid options for executor ' in reason
                            and reason.endswith('. Correct the selection or clear it with null.')):
                        return
        if reason.startswith('Invalid task attributes: '):
            self.initial_attributes(turn, attributes, step, feedback, reason)
            return
        # Scope failures preserve the rejected subsequence, including repeats.
        owner = turn['assigned_agent']
        action = 'fan-out' if fanout else 'delegate'
        if reason.endswith(f" You may only {action} sub-tasks to yourself ({owner!r}), or escalate."):
            parts = '; '.join(f'{name!r} (non-manager owners may only delegate to themselves)' for name in targets)
            _require(parts and reason == (f'Invalid {label}: {parts}. You may only {action} sub-tasks '
                                          f'to yourself ({owner!r}), or escalate.'), code)
            return
        prefix = f"Invalid {label}: you are on team {turn['team']!r}, but "
        suffix = '. Pick agents on your own team or yourself, or escalate.'
        _require(reason.startswith(prefix) and reason.endswith(suffix), code)
        remaining = iter(targets)
        for part in reason[len(prefix):-len(suffix)].split('; '):
            self.budget.step()
            target = next((name for name in remaining if part.startswith(f'{name!r} (')), None)
            _require(target and (part == f'{target!r} (not on a team)' or
                     part.startswith(f"{target!r} (on team '") and part.endswith("')") and
                     part != f"{target!r} (on team {turn['team']!r})"), code)

    def attribute_order(self, decision: Any, logged: dict) -> None:
        """Compare only the maps the writer traverses when collecting field errors."""
        children = decision.children if decision.action == 'fanout' else [decision]
        applied = logged['children'] if decision.action == 'fanout' else [logged]
        for first, other in zip(children, applied, strict=True):
            self.budget.work(1 + len(first.then))
            for leg, copy in zip((first, *first.then), (other, *(other.get('then') or ())), strict=True):
                values = leg.attributes
                if type(values) is dict:
                    self.budget.work(len(values))
                    self.budget.reserve(128 + 16 * len(values))
                    _require(list(values) == list(copy['attributes']), 'ordinary_feedback_reason')

    def initial_attributes(self, turn: dict, attributes: dict, step: int, feedback: int, reason: str) -> None:
        """A single possible definition snapshot must explain every initial field error."""
        from runtime.task_attributes import AttributeValidationError, validate_values

        code = 'ordinary_feedback_reason'
        known = {}
        for values in attributes.values():
            if type(values) is dict:
                for key in values:
                    self.budget.step()
                    known[key] = None
        histories, order = self.proposal_versions(known, initial=True)
        low, high, _, _ = self.validation_bounds(histories, order, step, feedback, step, feedback,
                                                  {self.source, turn['id']})
        current = {}
        for cut in range(high + 1):
            self.budget.step()
            if cut:
                _, definition, version = order[cut - 1]
                current[definition] = histories[definition][1][version - 1]
            if cut < low:
                continue
            errors = {}
            for path, values in attributes.items():
                self.budget.step()
                if type(values) is not dict:
                    errors[path] = ['expected_object']
                    continue
                self.budget.work(len(values) + len(current))
                self.budget.reserve(2048 * (len(values) + len(current)))
                try:
                    validate_values(values, current.values())
                except AttributeValidationError as exc:
                    errors.update({f'{path}.{key}': failures for key, failures in exc.errors.items()})
            if errors and reason == f'Invalid task attributes: {errors}':
                return
        _require(False, code)

    def join_display(self, member: tuple, selection: tuple, report: Any, joined: int) -> tuple:
        """Match the writer's task-wide latest row without using it to settle the current SID."""
        code = 'ordinary_history'
        task, _, events = selection
        key, sid, current = member[:3]
        if key in self.worker_turns:
            posts = self.worker_turns[key].posts
            if not posts:
                return None, None
            latest = posts[-1]
            return latest['id'], dict(verdict=latest['verdict'], confidence_score=latest['confidence_score'] or 0)
        latest = self.rows('task_results', 'task_id=? AND id=(SELECT max(id) FROM task_results '
                           'INDEXED BY idx_cleanup_results_task_agent_id WHERE task_id=?)',
                           (key, key), ('id', 'agent', 'session_id'))
        self.budget.work(3 * len(events))
        if not latest:
            _require(current is None and not any(e['action'] == 'completion_report' for e in events), code)
            return None, None
        row = _one(latest, code)
        _require(row['agent'] == task['assigned_agent'], code)
        if row['session_id'] == '':
            return self.feedback_display(task, events, member, row['id'])
        if task['task_type'] == 'task':
            # A missing system row must not silently fall back to its POST.
            last = max((e['id'] for e in events if e['action'] == 'completion_report'), default=0)
            _require(not any(e['action'] == 'orchestration_step' and e['id'] > last
                             and e['payload']['decision']['action'] == 'feedback' for e in events), code)
        if current is not None:
            _require(row['id'] == current and row['session_id'] == sid, code)
        else:
            # The manager can have delegated before a later no-POST
            # failure. Authenticate the earlier POST in its own interval.
            earlier = row['session_id']
            _require(task['task_type'] == 'task' and earlier and earlier != sid, code)
            starts = [e for e in events if e['action'] == 'session_start']
            _require(len(starts) >= 2 and starts[-1]['payload']['session_id'] == sid
                     and starts[-2]['payload']['session_id'] == earlier, code)
            interval = [e for e in events if starts[-2]['id'] <= e['id'] < starts[-1]['id']]
            prior = _one(self.rows('task_results', 'task_id=? AND session_id=?', (key, earlier),
                                   selected_index='idx_cleanup_results_task_agent_id'), code)
            _require(prior['id'] == row['id'], code)
            report, completion, _ = self.report(dict(task, status='in_progress', current_session_id=earlier),
                                                 prior, interval, manager=True, settled=True)
            _require(completion < starts[-1]['id'] < joined, code)
        if report is None:
            # A control can close a member with an attributed POST.
            raw = _one(self.rows('task_results', 'id=?', (current,)), code)
            self.budget.reserve(32768 + 80 * sum(len(v.encode()) for v in raw.values() if type(v) is str))
            report = self.db._row_to_completion_report(key, raw)
        return row['id'], dict(verdict=report.verdict, confidence_score=report.confidence)

    def past_members(self, decision: Any, lower: int, spawn: dict, end: int, key: str, *,
                     effects: list | None = None) -> tuple:
        from runtime.workflows.coding_start_history import same

        code = 'ordinary_history'
        ids = spawn['payload']['children_ids']
        legs = decision.children
        _require(decision.action in ('fanout', 'parallel') and spawn['agent'] == self.agent and key in ids
                 and 1 <= len(ids) == len(set(ids)) == len(legs) <= 8
                 and same(spawn['payload'], dict(agent=self.agent, width=len(ids), children_ids=ids)), code)
        changes = effects
        if changes is None:
            changes = self.rows('audit_log', "task_id=? AND id>? AND id<? AND action IN "
                                "('fanout_spawned','fanout_join','chain_auto_advance')",
                                (self.source, lower, end), ('id', 'agent', 'action', 'payload'),
                                selected_index='idx_audit_log_task_id')
        _require(len(changes) == 2 and changes[0]['id'] == spawn['id']
                 and changes[1]['action'] == 'fanout_join' and changes[1]['agent'] == 'orchestrator', code)
        joined = changes[1]
        # A displaced duplicate after the manager's next start is still a
        # conflicting receipt for this batch. Seek the parent's other joins.
        for other in self.rows('audit_log', "task_id=? AND action='fanout_join' AND id!=?",
                               (self.source, joined['id']), ('payload',), selected_index='idx_audit_log_task_id'):
            other_ids = _strict_object(other['payload'], self.budget)['children_ids']
            self.budget.work(len(other_ids))
            _require(type(other_ids) is list and set(ids).isdisjoint(other_ids), code)
        members, selections = [], []
        for i, (cid, leg) in enumerate(zip(ids, legs, strict=True)):
            self.budget.step()
            report, member, selection = self.join_member(cid, leg, leg.prompt, lower, spawn['id'],
                                                          advanced=False, fanout_index=i, joined=joined['id'])
            _require(member[3] < joined['id'], code)
            self.budget.work(len(selection[2]))
            _require(all(spawn['id'] < e['id'] < joined['id'] for e in selection[2] if e['action'] in (
                'session_start', 'session_end', 'completion_report', 'task_native_launch_boundary',
                'task_cancelled', 'orchestration_step')), code)
            if member[1] is None and member[11] == 'failed':
                self.budget.reserve(256)
                self.joined_failures[cid] = joined['id']
            members.append((member, report))
            selections.append(selection)
        return joined, members, selections

    def past_join(self, decision: Any, spawn: dict, joined: dict, evidence: list, selections: list,
                  accepted: int, limit: int) -> tuple:
        from types import SimpleNamespace
        from runtime.models import TaskStatus
        from runtime.orchestrator.fanout import FanoutState, build_fanout_join_context, collect_child_join_info
        from runtime.workflows.coding_start_history import same

        ids = spawn['payload']['children_ids']
        for member in self.inner_members:
            self.budget.step()
            _require(spawn['id'] < member[3] < joined['id']
                     and (member[2] is None or accepted < member[2] < limit), 'ordinary_feedback_allocation')
            proof = self.worker_turns.get(member[0])
            if proof:
                self.worker_bounds(proof, member, spawn['id'], joined['id'], accepted, limit)
        children, reports, members = [], {}, []
        for (member, report), selection in zip(evidence, selections, strict=True):
            self.budget.step()
            task, leg, events = selection
            if (task['task_type'] == 'subtask' and not (leg.then or leg.expect_verdict is not None)
                    and (task['status'] in ('completed', 'failed') or task['status'] == 'cancelled'
                         and member[1] and member[2] is None)):
                self.worker_intervals(task, events, member, spawn['id'], joined['id'], accepted, limit)
            self.budget.reserve(4096 + 16 * sum(len(v) for v in task.values() if type(v) is str))
            children.append(SimpleNamespace(**dict(task, status=TaskStatus(task['status']))))
            display, reports[member[0]] = self.join_display(member, selection, report, joined['id'])
            members.append((*member, display))
        # Only an earlier winner needs *all* of its producers retired.
        # The current join can still be waiting on its closing producer.
        for member in (*members, *self.inner_members):
            self.budget.step()
            self.retired.setdefault(member[0], (member[4], ()))
        context = build_fanout_join_context(parent_task_id=self.source,
            fanout=FanoutState(ids, [], len(ids), self.agent, decision.join_summary),
            child_results=collect_child_join_info(children, child_reports=reports))
        payload = joined['payload']
        if type(payload) is not dict:
            payload = _strict_object(payload, self.budget)
        _require(same(payload['children_ids'], ids), 'ordinary_join_order')
        _require(same(payload, dict(width=len(ids), children_ids=ids, context_markdown=context)), 'ordinary_history')
        return spawn['id'], joined['id'], tuple(members)

    def current_chain(self, step: int) -> list[str]:
        """A displaced note or a delayed start cannot resolve a rival allocation."""
        children = self.rows('tasks', 'parent_task_id=?', (self.source,),
                             ('id', 'assigned_agent', 'current_session_id', 'status'), selected_index='idx_tasks_parent')
        current = []
        for child in children:
            self.budget.step()
            if child['id'] not in self.source_carriers and not self.historical(child, step):
                current.append(child['id'])
        return current

    def proposal_versions(self, proposed: dict, *, initial: bool = False) -> tuple[dict, list]:
        """Seek only owners of proposed fields and their contiguous immutable versions."""
        from runtime.task_attributes import validate_definition
        from runtime.workflows.coding_authority_history import _bounded_rows
        from runtime.workflows.coding_start_history import same

        code = 'ordinary_chain_feedback'
        columns = ('version', 'key', 'type', 'name', 'description', 'constraints_json', 'recorded_at', 'archived_at')
        text, optional = ('text',), ('text', 'null')
        types = (('integer',), text, text, text, optional, text, text, optional)
        histories, order, verified = {}, [], set()
        for key in proposed:
            self.budget.step()
            # Two submitted names may be reserved to one definition.
            # Only an initial rejection can have unresolved spellings.
            if initial and key in verified:
                continue
            owners = self.rows('task_attribute_key_owners', 'key=?', (key,))
            if initial and not owners:
                self.absent('task_attribute_definition_versions INDEXED BY idx_task_attribute_versions_key '
                            'WHERE key=?', key)
                continue
            owner = _one(owners, code)
            definition = owner['definition_id']
            _require(re.fullmatch(r'[a-z][a-z0-9_]{0,63}', key) and definition not in histories, code)
            state = _one(self.rows('task_attribute_definitions', 'definition_id=?', (definition,)), code)
            versions, keys = [], set()
            # Retain the relative insertion order in this one append-only
            # table. Never compare a rowid to an audit id or a task clock.
            with closing(_bounded_rows(self.conn, 'task_attribute_definition_versions', columns, types, self.budget,
                         where='definition_id=?', args=(definition,), with_rowid=True,
                         selected_index='sqlite_autoindex_task_attribute_definition_versions_1')) as rows:
                for raw in rows:
                    self.budget.reserve(4096 + 8 * sum(len(v) for v in raw if type(v) is str))
                    record = dict(zip(columns, raw[1:1 + len(columns)], strict=True))
                    record.update(definition_id=definition, created_at=state['created_at'],
                                  constraints=_strict_object(record.pop('constraints_json'), self.budget))
                    fields = {k: record[k] for k in ('key', 'type', 'name', 'description', 'constraints')}
                    _require(record['version'] == len(versions) + 1 and same(validate_definition(**fields), fields)
                             and (not versions or not versions[-1]['archived_at']), code)
                    if not versions:
                        _require(record['recorded_at'] == state['created_at'], code)
                    if record['archived_at'] is not None:
                        _require(versions and record['archived_at'] == record['recorded_at']
                                 and same(fields, {k: versions[-1][k] for k in fields}), code)
                    name = record['key']
                    if name not in keys:
                        reserved = owner if name == key else _one(
                            self.rows('task_attribute_key_owners', 'key=?', (name,)), code)
                        _require(reserved['definition_id'] == definition
                                 and reserved['reserved_at'] == record['recorded_at'], code)
                        if initial:
                            self.absent('task_attribute_definition_versions INDEXED BY idx_task_attribute_versions_key '
                                        'WHERE key=? AND definition_id!=?', name, definition)
                            verified.add(name)
                        keys.add(name)
                    versions.append(record)
                    order.append((raw[0], definition, len(versions)))
            _require(key in keys and len(versions) == state['current_version']
                     and versions[-1]['archived_at'] == state['archived_at'], code)
            histories[definition] = state, versions
        self.budget.work(len(order) * len(order).bit_length())
        order.sort()
        return histories, order

    def validation_bounds(self, histories: dict, order: list, step: int, first: int, trigger: int,
                          clear: int, tasks: set[str]) -> tuple[int, int, int, int]:
        """Intersect audit constraints with the append order, including unaudited direct DB edits."""
        from runtime.workflows.coding_start_history import same

        code = 'ordinary_chain_feedback'
        self.budget.reserve(1024 * len(order))
        positions = {(definition, v): i for i, (_, definition, v) in enumerate(order, 1)}
        bounds = []
        # A route commits its version and config event together. Look on
        # both sides of the interval, including edits after a captured wake.
        edits = self.rows('audit_log', "task_id=? AND action='org_config_write'", ('config:task_attributes',),
                          ('id', 'agent', 'payload'), selected_index='idx_audit_log_task_id')
        seen = set()
        for edit in edits:
            body = _strict_object(edit['payload'], self.budget)
            definition = body['definition_id']
            if definition not in histories:
                continue
            state, versions = histories[definition]
            after = body['after']
            v, used = after['version'], after['first_used_at']
            _require(type(v) is int and 1 <= v <= len(versions) and used in (None, state['first_used_at']), code)
            at = positions[definition, v]
            _require(at not in seen, code)
            seen.add(at)
            record = versions[v - 1]
            archived = record['archived_at'] is not None
            operation = 'create' if v == 1 else 'archive' if archived else 'update'
            before = None if v == 1 else dict(versions[v - 2], first_used_at=used, archived=False)
            _require(edit['agent'] == 'founder' and same(body, dict(section='task_attributes', tiers=['org'],
                     operation=operation, definition_id=definition, before=before, actor_kind='founder',
                     after=dict(record, first_used_at=used, archived=archived))), code)
            bounds.append((edit['id'], at, at, True))
        # A set on the source, carrier or chain member witnesses the
        # definition in force, even if that version had no config audit.
        for task_id in tasks:
            uses = self.rows('audit_log', "task_id=? AND action='task_attribute_set'", (task_id,),
                             ('id', 'agent', 'payload'), selected_index='idx_audit_log_task_id')
            for use in uses:
                body = _strict_object(use['payload'], self.budget)
                definition = body['definition_id']
                if definition not in histories:
                    continue
                state, versions = histories[definition]
                v = body['definition_version']
                _require(type(v) is int and 1 <= v <= len(versions) and state['first_used_at'], code)
                row = _one(self.rows('task_attribute_value_events', 'task_id=? AND definition_id=? AND revision=?',
                                     (task_id, definition, body['revision'])), code)
                self.budget.reserve(1024 + 8 * len(row['new_value_json']))
                _require(row['definition_version'] == v and row['actor_id'] == body['actor_id'] == use['agent']
                         and row['actor_kind'] == body['actor_kind'] and row['new_present'] == 1
                         and same(body['new'], dict(present=True, value=json.loads(row['new_value_json']))), code)
                bounds.append((use['id'], positions[definition, v],
                               positions.get((definition, v + 1), len(order) + 1) - 1, False))
        self.budget.work(len(bounds) * (1 + len(bounds).bit_length()))
        floor = initial_low = later_low = 0
        initial_high = later_high = len(order)
        for audit, low, high, inserted in sorted(bounds):
            # Config insertion changes the cut. A use merely observes it.
            _require(floor + int(inserted) <= high, code)
            floor = max(floor, low)
            if audit < step:
                initial_low = floor
            if audit >= first:
                initial_high = min(initial_high, high - int(inserted))
            if audit < trigger:
                later_low = floor
            if audit > clear:
                later_high = min(later_high, high - int(inserted))
        return initial_low, initial_high, later_low, later_high

    def archived_feedback(self, task: dict, action: Any, members: list, feedback: dict, prefix: str,
                          step: int, selections: list, announcement: int | None = None) -> None:
        """Prove one possible ordered validation outcome, not an unrecorded rollback instant."""
        from runtime.task_attributes import AttributeValidationError, validate_values
        from runtime.workflows.coding_start_history import same

        code = 'ordinary_chain_feedback'
        trigger = members[-1]
        _require(action is not None and action.kind == 'advance' and trigger[2]
                 and feedback['id'] > trigger[3] and feedback['agent'] == 'orchestrator', code)
        proposed = action.next_leg.attributes
        _require(type(proposed) is dict and proposed, code)
        path = f'{prefix}then[{action.next_step_index - 1}].attributes.'
        reason = task['note']
        expected = dict(step_number=task['orchestration_step_count'], decision=dict(action='feedback', reason=reason))
        _require(type(reason) is str and same(feedback['payload'], expected), code)
        self.budget.reserve(4096 * len(proposed))
        histories, order = self.proposal_versions(proposed)
        first_events = selections[0][2]
        self.budget.work(len(first_events) + len(members))
        first = announcement or min(e['id'] for e in first_events if e['action'] in (
            'task_created', 'task_attachment_added', 'session_start', 'task_native_launch_boundary', 'task_attribute_set'))
        initial_low, initial_high, later_low, later_high = self.validation_bounds(
            histories, order, step, first, trigger[3], feedback['id'],
            {self.source, task['id'], *(member[0] for member in members)})
        # Walk the single merged stream. A successful proposal must
        # precede the refusal. Every tested cut validates ALL fields in
        # proposal order, including the ones absent from the error map.
        current = {}
        admitted = False
        for cut, (_, definition, version) in enumerate(order, 1):
            self.budget.step()
            current[definition] = histories[definition][1][version - 1]
            if not (later_low <= cut <= later_high if admitted else initial_low <= cut <= initial_high):
                continue
            self.budget.work(4 * len(proposed))
            self.budget.reserve(2048 * len(proposed))
            try:
                validate_values(proposed, current.values())
            except AttributeValidationError as exc:
                if admitted:
                    errors = {path + k: reasons for k, reasons in exc.errors.items()}
                    if reason == f'Invalid task attributes: {errors}; no next leg created':
                        return
            else:
                admitted = True
        raise ValueError(code)

    def delegated_review(self, task: dict, after: int, verdict: str | None, code: str,
                         before: int | None = None) -> int:
        from runtime.workflows.coding_start_history import same

        agent = task['assigned_agent']
        rows = self.rows('audit_log', "task_id=? AND action='review_verdict'", (task['id'],),
                         ('id', 'agent', 'payload'), selected_index='idx_audit_log_task_id')
        if self.manager_actor(agent):
            _require(not rows, code)
            return after
        review = _one(rows, code)
        manager = self.db._workflow_continuation.org.orchestrator.teams.manager_for_team(task['team'])
        reviewer = self.agent if manager.kind == 'human' else manager.name
        if verdict is None:
            verdict = 'approved' if task['status'] == 'completed' else 'rejected'
        _require(after < review['id'] and (before is None or review['id'] < before)
                 and review['agent'] == reviewer and same(_strict_object(review['payload'], self.budget),
                     dict(verdict=verdict, reviewed_agent=agent, feedback=task['note'])), code)
        return review['id']

    def carrier(self, child: dict, leg: Any, step: int, announcement: int, index: int, steps: list) -> tuple:
        from runtime.orchestrator.task_selection import override_fields
        from types import SimpleNamespace

        code = 'ordinary_carrier'
        key = child['id']
        rows = self.rows('tasks', 'parent_task_id=?', (key,), ('id',))
        changes = self.rows('audit_log', "task_id=? AND action='chain_auto_advance'", (key,),
                            ('id', 'agent', 'action', 'payload'), selected_index='idx_audit_log_task_id')
        _require(1 <= len(rows) == len(changes) + 1 <= len(leg.then) + 1, code)
        self.budget.work(len(rows) * 3)
        for entry in changes:
            entry['payload'] = _strict_object(entry['payload'], self.budget)
        # The first leg inherits the carrier selection, without a second
        # retry edge, attachment claim or initial attribute assignment.
        first = changes[0]['payload']['triggering_child_id'] if changes else rows[0]['id']
        members, selections, policy, action = self.chain_members(
            leg, step, changes, first, parent=key, announcement=announcement)
        _require({r['id'] for r in rows} == {m[0] for m in members}, code)
        initial = selections[0][0]
        fields = ('model_override', 'reasoning_effort_override', 'override_source')
        _require(all(child[name] == initial[name] for name in fields), code)
        # Compare the actual actor too, including a retry with inherited provenance.
        overrides = override_fields(SimpleNamespace(**initial))
        _require([(e['agent'], e['payload']) for e in selections[0][2] if e['action'] == 'task_created']
                 == ([(child['override_source'], overrides)] if overrides else []), code)
        later = tuple(self.join_selection(*selection, ()) for selection in selections[1:])
        self.inner_members.extend(members)
        last = selections[-1][0]
        trigger = members[-1]
        if steps:
            _require(child['status'] == 'failed', code)
            feedback = _one(steps, code)
            self.archived_feedback(child, action, members, feedback, f'children[{index}].', step, selections, announcement)
            return (tuple(members), later, policy, feedback['id']), feedback['id']
        completion = trigger[3]
        if action is None and last['status'] == 'completed':
            # The clear won without an authenticated terminal action.
            _, _, expected, completion = policy
            note = f"carrier leg {last['id']} outcome unverifiable: no exact authenticated report"
            if expected is not None:
                note += f" (expected {expected!r})"
            _require(child['status'] == 'failed' and child['note'] == note, code)
        elif action is None:
            # Only the current outcome can advance. The failure writer
            # independently uses the latest authenticated display verdict.
            proof = self.worker_turns.get(last['id'])
            verdict = proof.posts[-1]['verdict'] if proof and proof.posts else trigger[-1]
            if last['status'] == 'failed' and not (proof and proof.waits and proof.waits[-1][3] is None):
                completion = self.delegated_review(last, completion, verdict, code)
            _require(child['status'] == 'failed' and last['status'] in ('failed', 'cancelled')
                     and child['note'] == (
                         f"carrier chain leg {last['id']} failed; causal_leaf_id={last['id']}; "
                         f"causal_status={last['status']}; causal_verdict={verdict or '(none)'}; "
                         f"causal_revisit_of_task_id={last['revisit_of_task_id'] or '(none)'}; "
                         f"causal_reason={last['note'] or '(no summary)'}"), code)
        elif action.kind == 'advance':
            # Validation and INSERT rollback both clear this same chain. The
            # complete child range above rules out a committed successor.
            _require(child['status'] == 'failed' and child['note'] ==
                     f"carrier next-leg admission failed after {last['id']}; no next leg created", code)
        elif action.reason == 'chain_complete':
            _require(child['status'] == 'completed' and child['note'] == 'carrier chain complete', code)
        else:
            message = (f"carrier verdict mismatch: expected {action.expected!r}, got {action.actual!r}"
                       if action.reason in ('verdict_mismatch', 'reviewer_non_approve')
                       else f"carrier chain aborted after {last['id']}")
            _require(child['status'] == 'failed' and child['note'] == message, code)
        if child['status'] == 'failed':
            completion = self.delegated_review(child, completion, None, code)
        return (tuple(members), later, policy), completion

    def join_members(self, decision: Any, step: int, changes: list, feedback: dict | None, result_id: int) -> tuple:
        from runtime.orchestrator.fanout import FanoutState
        from runtime.workflows.coding_start_history import same

        code = 'ordinary_join_order'
        task = self.task
        selections = []

        def verified(members: list, *, fanout: bool) -> tuple:
            ids = tuple(m[0] for m in members)
            _require(len(set(ids)) == len(ids), code)
            return tuple((*member, self.join_selection(*selection, ids if fanout or i == 0 else ()))
                         for i, (member, selection) in enumerate(zip(members, selections, strict=True)))

        if decision.action in ('fanout', 'parallel'):
            _require(feedback is None, code)
            spawn = _one(changes, code)
            legs = decision.children
            ids = spawn['payload']['children_ids']
            _require(spawn['action'] == 'fanout_spawned' and spawn['agent'] == self.agent
                     and type(ids) is list and len(ids) == len(set(ids)) == len(legs) and 1 <= len(ids) <= 8
                     and same(spawn['payload'], dict(agent=self.agent, width=len(ids), children_ids=ids))
                     and set(self.join['ordinary_task_ids']) == set(ids), code)
            details = []
            note = []
            members = []
            for index, (key, leg) in enumerate(zip(ids, legs)):
                detail = dict(agent=leg.agent, prompt=leg.prompt)
                detail.update(leg.model_dump(include={'attributes', 'model', 'reasoning_effort'}, exclude_unset=True))
                if leg.revisit_of_task_id is not None:
                    detail['revisit_of_task_id'] = leg.revisit_of_task_id
                if leg.expect_verdict is not None:
                    detail['expect_verdict'] = leg.expect_verdict
                if leg.attachments:
                    detail['attachments'] = [ref.model_dump(exclude_none=True) for ref in leg.attachments]
                if leg.then:
                    detail['then'] = [
                        dict(agent=item.agent, prompt=item.prompt, expect_verdict=item.expect_verdict,
                             **(dict(attachments=[ref.model_dump(exclude_none=True) for ref in item.attachments])
                                if item.attachments else {}),
                             **item.model_dump(include={'attributes', 'model', 'reasoning_effort'}, exclude_unset=True))
                        for item in leg.then]
                details.append(detail)
                note.append(f'{leg.agent}={key}')
                _, member, selection = self.join_member(key, leg, leg.prompt, step, spawn['id'],
                                                        advanced=False, fanout_index=index)
                members.append(member)
                selections.append(selection)
            expected = FanoutState(ids, details, len(ids), self.agent, decision.join_summary)
            _require(task['active_fanout'] == expected.serialize()
                     and task['note'] == f'Fan-out to {len(ids)} children: ' + ', '.join(note), code)
            repairable = not self.inner_members and all(
                c['status'] == 'completed' and c['task_type'] == 'subtask' for c, _, _ in selections)
            for proof in self.worker_turns.values():
                self.budget.work(1 + len(proof.posts))
                _require(all(post['id'] > result_id for post in proof.posts), 'ordinary_feedback_allocation')
            return verified(members, fanout=True), (), repairable

        _require(decision.action == 'delegate' and (decision.then or decision.expect_verdict is not None)
                 and not self.join['ordinary_task_ids']
                 and task['active_fanout'] is None and len(changes) <= len(decision.then), code)
        if feedback is None:
            prefix = f'Delegated to {decision.agent} (child='
            note = task['note']
            _require(note.startswith(prefix) and note.endswith(')'), code)
            first = note[len(prefix):-1]
        else:
            current = self.current_chain(step)
            first = changes[0]['payload']['triggering_child_id'] if changes else _one(current, code)
        members, selections, policy, action = self.chain_members(decision, step, changes, first)
        if feedback is not None:
            _require(current == [m[0] for m in members], code)
            trigger = members[-1]
            self.archived_feedback(task, action, members, feedback, '', step, selections)
            row = _one(self.rows('task_results', 'task_id=? AND id>?', (self.source, result_id),
                                 selected_index='idx_cleanup_results_task_agent_id'), code)
            _require(result_id < trigger[2] < row['id'] and row['agent'] == self.agent and row['session_id'] == ''
                     and row['status'] == 'completed' and row['confidence_score'] == 0
                     and row['output_summary'] == task['note'] and row['risks_flagged'] == '[]'
                     and all(row[k] is None for k in ('decision_json', 'verdict', 'waiting_on_job_ids', 'local_ci',
                         'learnings', 'duration_seconds', 'token_count', 'output_dir')), code)
            policy = policy, feedback['id'], row['id'], task['note']
        else:
            _require(self.current_chain(step) == [m[0] for m in members], code)
            if action is not None and action.kind == 'advance':
                self.delegated_review(selections[-1][0], members[-1][3], members[-1][-1], code)
        checked = verified(members, fanout=False)
        self.finish_history(tuple(m[0] for m in checked), step)
        if self.history:
            policy = policy, tuple(self.history)
        # A mismatch, terminal failure or rolled-back advance has only
        # its native handoff, never paid repair.
        return checked, policy, bool(action and action.reason == 'chain_complete')

    def chain_members(self, decision: Any, step: int, changes: list, key: str, *,
                      parent: str | None = None, announcement: int | None = None) -> tuple:
        from runtime.models import ChainLeg
        from runtime.orchestrator.chain import ChainState, build_prior_leg_context, compute_advance_action
        from runtime.orchestrator.run_step import _reviewer_agents_for
        from runtime.workflows.coding_start_history import same

        code = 'ordinary_join_order'
        chain = ChainState(0, decision.expect_verdict, decision.then, step)
        reviewers = _reviewer_agents_for(self.db._workflow_continuation.org.orchestrator)
        # Historical chain proof can also be part of a tagged delivery's queue key.
        policy = reviewers, tuple(sorted(self.db.get_reviewer_agents_pair().items()))
        leg = decision if parent is None else ChainLeg(agent=decision.agent, prompt=decision.prompt)
        brief, lower = decision.prompt or '', step
        members, selections = [], []
        for index in range(len(changes) + 1):
            self.budget.step()
            report, member, selection = self.join_member(key, leg, brief, lower, announcement,
                                                         advanced=bool(index), parent=parent)
            members.append(member)
            selections.append(selection)
            chain.step_index = index
            if selection[0]['status'] != 'completed':
                _require(index == len(changes), code)
                return members, selections, policy, None
            # report() checked the current start and its unique same-agent
            # end. The terminal consumer logs the report only after that end.
            self.budget.work(len(selection[2]))
            _require(not any(e['action'] == 'session_end' and e['id'] > member[3] for e in selection[2]), code)
            if self.prior_allocation and parent is None and decision.then:
                _require(selection[0]['note'] == report.output_summary
                         and selection[0]['final_output_dir'] == report.output_dir, code)
            # Match _child_landed_terminal_report on this exact row. An
            # assessment alone leaves no NextStep after reserved keys are
            # removed. A NULL decision still goes through the legacy parser.
            from runtime.orchestrator.orchestrator import Orchestrator
            unusable = report.manager_self_evaluation is not None
            if not unusable and re.match(r'\s*\{', report.output_summary):
                self.budget.reserve(32768 + 80 * len(report.output_summary))
                self.budget.work(report.output_summary.count(':'))
                unusable = Orchestrator._parse_next_step(None, report).action in (
                    'delegate', 'fanout', 'parallel', 'workflow_start', 'workflow_control', 'workflow_wait')
            if unusable:
                leaf = selection[0]
                _require(index == len(changes) and leaf['note'] == report.output_summary
                         and leaf['final_output_dir'] == report.output_dir, code)
                review = self.delegated_review(leaf, member[3], report.verdict, code)
                return members, selections, (policy, 'unverifiable', chain.current_expect_verdict(), review), None
            action = compute_advance_action(chain=chain, report=report, completed_agent=leg.agent,
                                            reviewer_agents=reviewers)
            if index == len(changes):
                if parent is None and not decision.then:
                    _require(selection[0]['note'] == report.output_summary
                             and selection[0]['final_output_dir'] == report.output_dir, code)
                    if self.prior_allocation and decision.expect_verdict is not None:
                        # With no tail, both a match and a mismatch clear the
                        # one-leg chain. Bind the original wake to this interval.
                        # It cannot pay for a later turn.
                        _require(action.kind == 'wake' and action.reason in (
                            'chain_complete', 'verdict_mismatch'), code)
                        policy = policy, decision.expect_verdict, action.reason
                if parent is not None and action.kind == 'advance':
                    # A refused carrier advance leaves the trigger completed.
                    # Its terminal write must agree with the exact report.
                    _require(selection[0]['note'] == report.output_summary, code)
                return members, selections, policy, action
            advance = changes[index]
            payload = advance['payload']
            _require(action.kind == 'advance' and advance['action'] == 'chain_auto_advance'
                     and advance['agent'] == 'orchestrator' and member[3] < advance['id']
                     and same(payload, dict(leg_index=index + 1,
                         triggering_child_id=key, triggering_verdict=report.verdict,
                         chain_origin_step_audit_id=step, spawned_child_id=payload['spawned_child_id'])), code)
            leg = action.next_leg
            self.budget.reserve(4096 + 24 * (len(leg.prompt) + len(report.output_summary)))
            brief = leg.prompt + build_prior_leg_context(child_task_id=key, report=report)
            key, lower, announcement = payload['spawned_child_id'], member[3], advance['id']
        raise ValueError(code)

    def join_payments(self, debits: list, after: int, invocation: Any) -> tuple:
        from runtime.models import TaskRecord
        from runtime.orchestrator.launch_refusals import (
            _decode_history, _owner_key, _LIMIT, RefusalHistoryUnavailable,
        )
        from runtime.orchestrator.task_pause import fingerprint

        code = 'ordinary_join_payment'
        if not debits:
            return ()
        _require(len(debits) <= _LIMIT and debits[0]['id'] > after, code)
        self.budget.reserve(8192 + 8 * len(self.task['brief']) + 80 * sum(
            len(row['payload'].encode()) for row in debits))
        snapshot = fingerprint(TaskRecord(**self.task))
        owner = _owner_key(snapshot, self.agent, 'ordinary', None)
        rows = [(r['payload'], r['agent'] == self.agent) for r in reversed(debits)]
        _require(all(len(raw.encode()) <= 8192 for raw, _ in rows), code)
        try:
            history = _decode_history(rows, owner, True)
        except RefusalHistoryUnavailable:
            raise ValueError(code) from None
        _require(len(history) == len(debits), code)
        receipts = []
        for n, (event, row) in enumerate(zip(debits, reversed(history)), 1):
            self.budget.step()
            sid, attempt, identity = row['session_id'], row['attempt_id'], row['invocation_id']
            own = (self.refusal_check and invocation is not None
                   and (sid, attempt, identity) == (invocation.session_id, invocation.refusal_attempt_id,
                                                    invocation.identity))
            # Only the original failure writer may revisit its own unclosed
            # preparation. Neither this exception nor a debit certifies return.
            _require(row['count'] == n and (own or (
                row['disposition'] == 'bounded_admission'
                and row['refusal'].get('exception_class') == 'JournalCapacity')), code)
            self.absent('task_results WHERE task_id=? AND session_id=?', self.source, sid)
            self.absent('authority_policy_v2_session_bindings WHERE root_task_id=? AND manager_session_id=?',
                        self.source, sid)
            receipts.append((event['id'], sid, attempt, identity, hashlib.sha256(event['payload'].encode()).digest()))
        return tuple(receipts)

    def closing_owners(self, members: tuple, invocation: Any, generation: int) -> dict:
        """Select only the older native producers of this original join.

        This is a waiting predicate. After the wait the ordinary release
        checks apply without exception before any price or reservation.
        """
        if invocation is None or not invocation.join_overlap:
            return {}
        code = 'ordinary_producer_busy'
        org = self.db._workflow_continuation.org
        self.budget.work(len(members) + len(invocation.join_overlap))
        expected = {m[0]: (m[4], m[1]) for m in members}
        expected[self.source] = self.agent, self.task['current_session_id']
        closing_owners = {}
        pending = []
        matched = set()
        for work in invocation.join_overlap:
            key = work.item[1]
            if key not in expected:
                continue
            producer = work.invocation
            if producer is None:
                # The winning third loss publishes before run_step installs
                # any invocation. Bind the actual put, never an arbitrary
                # overlapping take of the same failed task.
                if key in self.exhausted:
                    _require(key not in matched and work.attachment is org
                             and work.publication is not None and work.publication[1] == self.source
                             and work.run is not None and not work.failures and work.released is None, code)
                    matched.add(key)
                    pending.append((work, None))
                continue
            agent, sid = expected[key]
            _require(key not in matched, code)
            matched.add(key)
            move = producer.move_reservation
            _require(sid and work.attachment is org and producer.orch is org.orchestrator
                     and producer.task.id == key and producer.agent == agent and producer.session_id == sid
                     and producer.admitted and producer.identity not in closing_owners
                     and move and move.owner_id == producer.identity and move.task_id == key
                     and move.session_id == sid and move.identity.agent_id == agent and move.identity.org_slug == self.org
                     and move.coordinator is producer.orch._team_moves
                     and not move.cleanup_failed and (key in self.open_stops or
                         move.quiescent and not producer.unsettled), code)
            if key in self.stopped:
                boundary = self.worker_turns[key].boundaries[-1]['payload']
                _require(producer.launch_observed and boundary['invocation_id'] == producer.identity
                         and boundary['attempt_id'] == producer.refusal_attempt_id, code)
                if key in self.open_stops:
                    store = self.db._task_pause_store
                    _require(move.owner_live and move.possible_launch and producer.attempt_committed
                             and store._live.get(producer.identity) is producer
                             and store._live_tasks.get(key, {}).get(producer.identity) is producer
                             and producer.orch._team_moves._reservations.get(producer.identity) is move, code)
            self.budget.work(len(move.repository_obligations))
            _require(all(move.repository_obligations.values()), code)
            if key in self.recoveries:
                receipt = self.recoveries[key]
                proof = producer.recovery_proof
                _require(producer.owner == 'recovery' and proof and proof['recovery_session_id'] == sid
                         and proof['origin_session_id'] == receipt['origin_session_id']
                         and proof['provider_session_id'] == receipt['provider_session_id']
                         and proof['deadline_at'] == receipt['expires_at'], code)
            else:
                _require(producer.owner == 'ordinary' and producer.recovery_proof is None, code)
            closing_owners[producer.identity] = producer
            pending.append((work, (producer.identity, id(move), key, agent, sid, producer.owner, generation)))
        _require(self.open_stops <= matched, code)
        invocation.join_pending = tuple(pending)
        return closing_owners

    def completed_join(self, result: dict, decision: Any, step: int, events: list, start: int,
                       root: str, source: tuple, invocation: Any) -> Join | None:
        """Authenticate one completed native join separately from its charges."""
        code = 'ordinary_join'
        self.budget.work(len(events))
        later = [e for e in events if e['action'] == 'orchestration_step' and e['id'] > step]
        feedback = _one(later, code) if later else None
        rows = self.rows('audit_log', "task_id=? AND id>? AND action IN "
                         "('chain_auto_advance','fanout_spawned','fanout_join','task_native_launch_boundary')",
                         (self.source, step), ('id', 'agent', 'action', 'payload'))
        self.budget.work(2 * len(rows))
        changes, debits = [], []
        for row in rows:
            if row['action'] == 'task_native_launch_boundary':
                debits.append(row)
            else:
                row['payload'] = _strict_object(row['payload'], self.budget)
                changes.append(row)
        if invocation is None and not debits:
            return None  # Discovery never supplies the original wake.
        if invocation is not None and invocation.join_overlap and not debits:
            invocation.selecting_original = True
            self.wait_for_stop = True
        prior = self.prior_notices(source[1], events, start)
        if invocation is None and len(debits) == 1:
            self.discovery_debit = debits[0]['id']
        members, policy, repairable = self.join_members(decision, step, changes, feedback, result['id'])
        terminal = feedback['id'] if feedback else max(m[3] for m in members)
        payments = self.join_payments(debits, terminal, invocation)
        # Native terminal failure, mismatch or rolled-back advance can wake the
        # manager once. Only its own writer can revisit that first refusal.
        if not repairable:
            _require(invocation is not None and (not payments or self.refusal_check and len(payments) == 1
                     and payments[0][1:4] == (invocation.session_id, invocation.refusal_attempt_id,
                                               invocation.identity)), 'ordinary_original_only')
        self.absent("task_completion_recoveries WHERE task_id=? AND state IN ('claimed','callback_accepted')",
                    self.source)
        control = _one(self.rows('task_pause_controls', 'root_task_id=?', (root,)), code)
        self.budget.reserve(512 + 24 * len(control['admission_journal_json'].encode()))
        store = self.db._task_pause_store
        pause = store.row_uncommitted(root)
        _require(pause and not pause['held'] and pause['generation'] == control['generation'], code)
        # Reuse the original, exact prepared-owner exception only for the
        # deciding invocation. No settled producer, job or move supplies it.
        producers = (*members, *self.inner_members)
        closing_owners = self.closing_owners(producers, invocation, pause['generation']) if not payments else {}
        if self.open_stops:
            self.budget.work(len(pause['journal']['entries']))
            present = {entry['task_id'] for entry in pause['journal']['entries'] if entry['id'] in closing_owners}
            _require(self.open_stops <= present, 'ordinary_producer_busy')
        versions = self.producers(pause, members[0], settled=True, invocation=invocation,
                                  closing_owners=closing_owners)
        bridge = self.db._workflow_continuation
        org = bridge.org
        orch = org.orchestrator
        own = invocation.identity if invocation and invocation.prepare_complete else None
        self.budget.work(len(store._promises) + len(orch._team_moves._reservations) + len(producers))
        for key, agent in [(self.source, self.agent), *((m[0], m[4]) for m in producers)]:
            self.budget.work(len(store._live_tasks.get(key, {})))
            active = org.sessions.get_active(key, agent)
            _require((not active or key in self.open_stops
                      and active == self.worker_turns[key].starts[-1]['payload']['session_id'])
                     and all(i == own or closing_owners.get(i) is value
                             for i, value in store.live_for_task(key)), code)
        keys = {self.source, *(m[0] for m in producers)}
        _require(not org._runner_admission_closed and not org._startup_publication_held
                 and orch._sessions is org.sessions
                 and not any(move.task_id in keys and i != own and i not in closing_owners
                             for i, move in orch._team_moves._reservations.items()), code)
        self.budget.work(len(payments) * len(store._promises))
        for _, sid, _, identity, _ in payments:
            if identity != own:
                _require(identity not in store._live and identity not in orch._team_moves._reservations
                         and not any(i == identity or session == sid for i, session in store._promises), code)
        stamp = self.db.db_path.stat()
        file_id = stamp.st_dev, stamp.st_ino
        _require(file_id == bridge._file_identity == orch._workflow_continuation._file_identity, code)
        identity = (bridge, orch._workflow_continuation, file_id, root, source, self.source, self.agent,
                    self.task['team'], self.task['revision_count'], self.task['orchestration_step_count'],
                    self.task['current_session_id'], result['id'], step, prior, members, policy,
                    tuple(c['id'] for c in changes), self.task['active_fanout'], pause['generation'],
                    versions, self.jobs(self.task), self.lineage(result),
                    hashlib.sha256((result['decision_json'] or result['output_summary']).encode()).digest(),
                    hashlib.sha256(self.task['brief'].encode()).digest())
        return Join(identity, payments, self.budget, self.authority)

    def legacy_binding(self, key: str, agent: str, sid: str, modern: bool) -> None:
        legacy = self.rows('audit_log', "task_id=? AND agent=? AND action='authority_policy_session_binding'",
                           (key, agent), ('payload',), selected_index='idx_audit_log_task_id')
        bindings = [_strict_object(r['payload'], self.budget) for r in legacy]
        selected = [v for v in bindings if v.get('session_id') == sid]
        if modern:
            _require(not selected, 'ordinary_mixed_binding')
        else:
            record = _one(selected, 'ordinary_legacy_binding')
            _require(record['mode'] in ('legacy_static', 'db_release'), 'ordinary_legacy_mode')

    def prove(self, result, *, settled, invocation):
        from runtime.orchestrator.orchestrator import Orchestrator
        from runtime.workflows.coding_start_history import same
        wait, members = self.membership()
        task = self.task
        _require(task['completed_at'] is None and not task['zombie_flagged_at'], 'ordinary_root')
        root, path = self.ancestry()
        self.absent('workflow_seq_consumption_receipts WHERE result_id=?', result['id'])
        self.absent('manager_supersessions WHERE predecessor_task_id=?', self.source)
        events = self.source_events = self.audits(self.source)
        self.legacy_binding(self.source, self.agent, task['current_session_id'], self.modern)
        report, completion, start = self.report(task, result, events, manager=True,
                                                settled=settled or self.join is not None)
        decision = Orchestrator._parse_next_step(None, report)
        _require(report.status == 'completed' and (self.join is not None or decision.action == 'delegate'
                 and not decision.then and decision.expect_verdict is None), 'ordinary_decision')
        n = task['orchestration_step_count']
        steps = [r for r in events if r['action'] == 'orchestration_step' and r['payload']['step_number'] == n]
        # A late attribute refusal appends feedback at the same number. The
        # first event must still be the exact authorizing decision. Validate
        # every later step against the proved trigger in completed_join.
        step = steps[0] if self.join is not None and len(steps) == 2 else _one(steps, 'ordinary_step')
        _require(start < completion < step['id'] and step['agent'] == 'orchestrator'
                 and same(step['payload'], dict(step_number=n, decision=decision.model_dump(exclude_none=True))),
                 'ordinary_step_body')
        if self.join is not None:
            return self.completed_join(result, decision, step['id'], events, start, root,
                                       (wait, members, path), invocation)
        # repair=False identifies the original tag even on a worker.
        # Only publication can precede the cancelled execution's end.
        child = self.child(decision, step['id'], settled=settled, publishing=not settled and invocation is None)
        prior_wait = self.jobs(task)
        for key in (self.source, child[0]):
            self.absent("task_completion_recoveries WHERE task_id=? AND state IN ('claimed','callback_accepted')", key)
        control = _one(self.rows('task_pause_controls', 'root_task_id=?', (root,)), 'ordinary_control')
        self.budget.reserve(512 + 24 * len(control['admission_journal_json'].encode()))
        pause = self.db._task_pause_store.row_uncommitted(root)
        _require(pause and not pause['held'] and pause['generation'] == control['generation'], 'ordinary_held')
        versions = self.producers(pause, child, settled=settled, invocation=invocation)
        lineage = self.lineage(result)
        result_digest = hashlib.sha256((result['decision_json'] or result['output_summary']).encode()).digest()
        return (self.org, wait, members, self.source, self.agent, task['team'], n, task['current_session_id'],
                result['id'], step['id'], task['revision_count'], child, pause['generation'], versions,
                result_digest, prior_wait, path, lineage)
