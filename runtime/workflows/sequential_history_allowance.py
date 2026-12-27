"""Run-owned growth allowance; independent of the org cancellation sum.

Only arithmetic on an already authenticated, fresh cancellation read set may
raise HistoryAllowanceExhausted. Reader, SQL, journal and clock failures retain
their original types. Source-session writers and proof ingress never call it.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from runtime.workflows.sequential_engine import SequentialRefusal
from runtime.workflows.sequential_history import _ReadBudget
from runtime.workflows.coding_authority_history import _CALL_ROW_LIMIT


class HistoryAllowanceExhausted(SequentialRefusal):
    def __init__(self) -> None:
        super().__init__('history_allowance_exhausted')


@dataclass(frozen=True)
class Room:
    bytes: int
    work: int
    rows: int
    sql: int


def identity_bytes(data: dict) -> int:
    run = data['workflow_seq_runs'][0]
    identity = sum(len(run[key].encode('utf8')) for key in (
        'id', 'source_task_id', 'source_principal', 'source_session_id', 'carrier_task_id'))
    visit = next((row for row in data['workflow_seq_visits'] if row['id'] == run['active_visit_id']), None)
    if visit is not None:
        identity += sum(len(visit[key].encode('utf8')) for key in (
            'id', 'task_id', 'principal', 'session_id') if visit[key] is not None)
    return identity


def cancel_room(data: dict) -> Room:
    # Exactly _reserve_generic_cancellation for ONE unfinished run. reserve()
    # adds one work unit before its 4096 traversal units. Never charged into H.
    return Room(16 * 1048576 + 128 * identity_bytes(data), 4097, 32, 65536)


def hold_room(data: dict) -> Room:
    """One event, its inbox notification and closure reference, at pinned caps.

    48 KiB event / 16 KiB inbox / 16 KiB closure: the event has three
    acquisition/materialization copies, two 24-copy decodes (run replay and
    wake derivation), and one canonical reconstruction copy: 52 total.
    Inbox and closure keep 64 and 48 copies,
    plus 64 KiB fixed row/container overhead.
    Closure reference is already inside the event, counted again deliberately.
    Identity copies follow the existing cancel derivation. Work covers the
    fixed hold/notification token walks, native keyed checks and reconstruction;
    32 rows and 65536 SQL steps cover the one event, inbox/pending and closure
    lookups. This room is separate from the existing org reservation.
    """
    return Room((3 + 2 * 24 + 1) * 49152 + 64 * 16384 + 48 * 16384 + 65536
        + 128 * identity_bytes(data), 4096, 32, 65536)


def pending_proof_room(data: dict) -> Room:
    """Still-future native callback and original proofs, before a legal hold.

    Every pinned generic output contract fits the 1 MiB document maximum.
    Base64 plus 16 KiB metadata bounds its carrier; generic_callback_bytes
    charges eight copies and reuses them within the fresh read. Terminal proof
    bytes take 3 selected-row copies, two (1 acquisition + 24 decode) passes,
    and 24 native-metadata decode copies: 77. Outer takes 3 + 1 + 24 + 24: 52.
    Once terminal exists, only its extra 25-copy closed-visit pass remains.
    Both proofs present, or a never-launched Held visit, owe no future ingress.

    The original scalar gates bound receipt metadata and a future SID at
    16 KiB. 64 KiB covers fixed row/container/status overhead; 128 identity
    copies cover native checks, including a not-yet-bound SID. Fixed-shape
    proofs (no document parse, and callback decision_json must be null) need
    at most 4096 work, 16 row acquisitions and 65536 indexed SQL steps.
    These are arithmetic only: proof ingress never invokes this check.
    """
    from runtime.workflows.sequential_contracts import DOCUMENT_OUTPUT_LIMIT, CALLBACK_METADATA_LIMIT
    total = Room(0, 0, 0, 0)
    proofs = {(row['visit_id'], row['kind']) for row in data['workflow_seq_evidence']}
    for visit in data['workflow_seq_visits']:
        if visit['state'] not in ('queued', 'running'):
            continue
        terminal = (visit['id'], 'terminal') in proofs
        outer = (visit['id'], 'outer') in proofs
        if terminal and outer:
            continue
        size = 52 * 16384 + 65536 + 128 * identity_bytes(data)
        if terminal:
            size += 25 * 16384
        else:
            carrier = 4 * ((DOCUMENT_OUTPUT_LIMIT + 2) // 3) + CALLBACK_METADATA_LIMIT
            size += 8 * carrier + 77 * 16384 + 16384
            if visit['session_id'] is None:
                size += 128 * 16384
        total = Room(total.bytes + size, total.work + 4096, total.rows + 16, total.sql + 65536)
    return total


def own_counters(budget: Any) -> Room:
    return Room(budget.consumed - getattr(budget, '_journal_bytes', 0),
        budget.traversed - getattr(budget, '_journal_traversed', 0),
        budget.accepted_rows - getattr(budget, '_journal_accepted_rows', 0),
        budget.sql_steps - getattr(budget, '_journal_sql_steps', 0))


def fresh_capacity() -> Room:
    meter = _ReadBudget()
    return Room(meter.remaining_bytes, meter.traversal_limit, _CALL_ROW_LIMIT, meter.sql_limit)


def require_room(data: dict, own: Room, capacity: Room, *,
                 native: tuple[int, int, int, int, bool] | None = None) -> None:
    run = data['workflow_seq_runs'][0]
    if run['state'] == 'finished' or run['progress'] == 'cancelling':
        return
    if native is not None:
        from runtime.workflows.coding_authority_history import _Budget
        used_bytes, used_work, used_rows, width, pending_callback = native
        room = native_cancel_room(data, width, pending_callback=pending_callback)
        meter = _Budget()
        if (used_bytes + room.bytes > meter.remaining_bytes
                or used_work + room.work > meter.traversal_limit
                or used_rows + room.rows > _CALL_ROW_LIMIT):
            raise HistoryAllowanceExhausted()
    cancel = cancel_room(data)
    hold = hold_room(data) if run['state'] == 'running' else Room(0, 0, 0, 0)
    pending = pending_proof_room(data)
    if any(getattr(own, key) + getattr(pending, key) + getattr(cancel, key) + getattr(hold, key) > getattr(capacity, key)
           for key in ('bytes', 'work', 'rows', 'sql')):
        raise HistoryAllowanceExhausted()


def native_cancel_room(data: dict, result_width: int, *, pending_callback: bool = True) -> Room:
    """Measure the bare result-owned cancel sample on the native ledger.

    The command uses the maximum operation key, a future hold's deterministic
    event id and 512 ASCII characters. The discriminator measures this bare
    command, including the final object walk as in active growth. Two native result
    rows cover a still-arriving callback plus the control: each projected cell
    takes one acquisition step and each non-id cell one metadata step, plus one
    page traversal step per new row. Once original terminal proof has arrived,
    its callback is already charged and is not reserved twice. A hold adds no
    native result. The sample allows six JSON bytes per reason character.
    It excludes assessment and delivery fields and surrogate-pair expansion.
    These are independent allowance-only terms, never the org reservation.
    """
    from runtime.infrastructure.workflow_coding_schema import _refuse_coding_metadata
    from runtime.workflows.coding_authority_history import _Budget
    from runtime.workflows.sequential_history import _bytes
    from runtime.workflows.sequential_engine import _identity
    run = data['workflow_seq_runs'][0]
    raw = _bytes(dict(action='workflow_control', workflow=dict(
        format='workflow-sequential-control@2', run_id=run['id'], operation_key='k' * 128,
        expected_cas=run['cas'] + 2,
        expected_held_event_id=_identity('event', run['id'], str(run['event_count'] + 1)),
        action='cancel', reason='r' * 512)))
    meter = _Budget()
    _refuse_coding_metadata(raw, location='task_results.decision_json', budget=meter)
    rows = 1 + int(pending_callback)
    return Room(len(raw) + 5 * 512, meter.traversed + rows * (2 * result_width), rows, 0)
